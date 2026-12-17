"""Read-aloud voice for lessons: speaks the text one word at a time at a typing pace.

Pacing is ours, not the speech engine's: LessonScreen schedules each word `word_seconds()`
after the last, so the voice runs at an exact words-per-minute no matter how fast the engine
talks. Two engines, same interface (available / status / set_language / say / stop / close),
both never raise:

- PiperSpeaker: Piper, an open-source offline neural voice (optional `voice` extra:
  piper-tts + sounddevice). Same voices on Windows, macOS and Linux; one voice per practice
  language, downloaded once on first use.
- WindowsSpeaker: Windows' built-in System.Speech, the fallback when Piper isn't installed.

make_speaker() picks Piper when it's installed."""
from __future__ import annotations
import base64
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path

STANDARD_WORD_CHARS = 5          # "words per minute" counts 5 characters (incl. space) as a word
MIN_WPM = 10.0
DEFAULT_WPM = 30.0               # before there's any typing to measure
SPEECH_WPM = 150.0               # ordinary conversational speech
PACES = {                        # Settings value -> label; see target_wpm()
    "match": "match my speed",
    "10": "10% faster than me",
    "25": "25% faster than me",
    "speech": "speech pace (150 wpm)",
}

_PS_SCRIPT = r"""
[Console]::InputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SetOutputToDefaultAudioDevice()
while (($l = [Console]::In.ReadLine()) -ne $null) {
  $p = $l.Split("`t", 3)
  try {
    switch ($p[0]) {
      'voice' {
        $v = $s.GetInstalledVoices() | ? { $_.Enabled -and $_.VoiceInfo.Culture.Name.StartsWith($p[1]) } | select -First 1
        if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }
      }
      'say'  { $s.Rate = [int]$p[1]; [void]$s.SpeakAsync($p[2]) }
      'stop' { $s.SpeakAsyncCancelAll() }
    }
  } catch {}
}
"""


def target_wpm(pace: str, typing_wpm: float) -> float:
    """The voice's pace: your own speed, a little ahead of it, or plain speech pace."""
    if pace == "speech":
        return SPEECH_WPM
    push = {"10": 1.10, "25": 1.25}.get(pace, 1.0)
    return max(typing_wpm, MIN_WPM) * push


def word_seconds(word: str, wpm: float) -> float:
    """How long a word (plus its following space) takes at `wpm` standard words per minute."""
    return (len(word) + 1) / STANDARD_WORD_CHARS * 60.0 / max(wpm, MIN_WPM)


def engine_rate(wpm: float) -> int:
    """System.Speech's -10..10 rate: normal speed up to speech pace, faster beyond it so each
    word still fits in its time slot instead of queueing up behind the previous one."""
    return max(0, min(10, round((wpm - SPEECH_WPM) / 15)))


class WindowsSpeaker:
    status = ""

    def __init__(self) -> None:
        self.available = sys.platform == "win32" and shutil.which("powershell") is not None
        self._proc: subprocess.Popen | None = None
        self._language = ""

    def _send(self, line: str) -> None:
        if not self.available:
            return
        try:
            if self._proc is None or self._proc.poll() is not None:
                encoded = base64.b64encode(_PS_SCRIPT.encode("utf-16-le")).decode()
                self._proc = subprocess.Popen(
                    ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if self._language:
                    self._proc.stdin.write(f"voice\t{self._language}\n".encode("utf-8"))
            self._proc.stdin.write((line.replace("\n", " ") + "\n").encode("utf-8"))
            self._proc.stdin.flush()
        except (OSError, ValueError):
            self.available = False   # no PowerShell / broken pipe: stay silent from now on

    def set_language(self, language: str) -> None:
        """Pick an installed voice for the practice language (en/es/fr/no); keeps the default
        voice when none is installed for it."""
        if language != self._language:
            self._language = language
            if self._proc is not None:
                self._send(f"voice\t{language}")

    def say(self, word: str, wpm: float) -> None:
        self._send(f"say\t{engine_rate(wpm)}\t{word}")

    def stop(self) -> None:
        if self._proc is not None:
            self._send("stop")

    def close(self) -> None:
        if self._proc is not None:
            try:
                self._proc.stdin.close()
                self._proc.wait(timeout=2)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                self._proc.kill()
            self._proc = None


# ---- Piper -------------------------------------------------------------------------------------

VOICE_DIR = Path.home() / ".typingapp" / "voices"
PIPER_VOICES = {                      # practice language -> Piper voice (each ~63 MB)
    "en": "en_US-lessac-medium",
    "es": "es_ES-davefx-medium",
    "fr": "fr_FR-siwis-medium",
    "no": "no_NO-talesyntese-medium",
}
LANGUAGE_NAMES = {"en": "English", "es": "Spanish", "fr": "French", "no": "Norwegian"}


def piper_installed() -> bool:
    try:
        import piper_tts  # noqa: F401
        import sounddevice  # noqa: F401
    except Exception:       # ImportError, or sounddevice finding no PortAudio library
        return False
    return True


def length_scale(wpm: float) -> float:
    """Piper's speaking-time multiplier: natural speed up to speech pace, then faster so each
    word still fits its slot (same idea as engine_rate for the Windows voice)."""
    return max(0.5, min(1.0, SPEECH_WPM / max(wpm, MIN_WPM)))


class PiperSpeaker:
    """Downloading, loading and synthesising all happen on one worker thread fed by a queue,
    so the UI never waits; `status` tells the lesson screen what the voice is doing."""

    def __init__(self, voice_dir: Path = VOICE_DIR) -> None:
        self.available = piper_installed()
        self.status = ""
        self._voice_dir = voice_dir
        self._language = ""
        self._voices: dict[str, object] = {}
        self._queue: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None

    def _put(self, item: tuple) -> None:
        if not self.available:
            return
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="piper-voice")
            self._thread.start()
        self._queue.put(item)

    def set_language(self, language: str) -> None:
        if language != self._language:
            self._language = language
            self._put(("lang", language))

    def say(self, word: str, wpm: float) -> None:
        self._put(("say", word, wpm))

    def stop(self) -> None:
        while True:                     # drop words not spoken yet
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        if self._language and self._language not in self._voices:
            self._queue.put(("lang", self._language))   # keep a voice load that hadn't run yet
        try:
            import sounddevice
            sounddevice.stop()
        except Exception:
            pass

    def close(self) -> None:
        if self._thread is not None:
            self.stop()
            self._queue.put(None)

    # ---- worker thread --------------------------------------------------------------------------

    def _run(self) -> None:
        while (item := self._queue.get()) is not None:
            try:
                if item[0] == "lang":
                    self._load(item[1])
                elif item[0] == "say":
                    self._speak(item[1], item[2])
            except Exception as error:   # a bad voice file or audio device must not kill the thread
                self.status = f"voice error: {error}"

    def _load(self, language: str) -> None:
        if language in self._voices:
            return
        from piper_tts import PiperVoice
        from piper_tts.download_voices import download_voice

        name = PIPER_VOICES.get(language, PIPER_VOICES["en"])
        model = self._voice_dir / f"{name}.onnx"
        if not model.exists():
            self.status = f"downloading the {LANGUAGE_NAMES.get(language, language)} voice (about 60 MB, once)…"
            self._voice_dir.mkdir(parents=True, exist_ok=True)
            download_voice(name, self._voice_dir)
        self.status = "loading voice…"
        voice = PiperVoice.load(model)
        list(voice.synthesize("."))       # the first synthesis is slow (~2 s); get it out of the way
        self._voices[language] = voice
        self.status = ""

    def _speak(self, word: str, wpm: float) -> None:
        voice = self._voices.get(self._language)
        if voice is None:
            return                         # still downloading/loading: skip rather than lag behind
        import numpy
        import sounddevice
        from piper_tts import SynthesisConfig

        chunks = list(voice.synthesize(word, SynthesisConfig(length_scale=length_scale(wpm))))
        if chunks:
            audio = numpy.frombuffer(b"".join(c.audio_int16_bytes for c in chunks), dtype=numpy.int16)
            sounddevice.play(audio, chunks[0].sample_rate)


def make_speaker():
    """Piper when installed (open source, same on every OS), else the Windows voice."""
    return PiperSpeaker() if piper_installed() else WindowsSpeaker()
