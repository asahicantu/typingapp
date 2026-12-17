"""Read-aloud voice for lessons: reads the lesson text aloud, sentence by sentence, at a pace
tied to your typing, and holds still when you stop.

How a lesson uses it (see LessonScreen._voice_step): the text is cut into speech_chunks()
(sentences, or ~12-word phrases where there's no punctuation). The voice speaks one chunk at a
time, at most one chunk ahead of your cursor, and is paused mid-sentence when you stop typing
or press Esc, then resumed from the same spot. The next chunks are synthesised in advance and
cached, so a new sentence starts without a gap.

Two engines with one interface — available, status, set_language, prepare(texts, wpm),
speak(text, wpm), busy(), pause(), resume(), stop(), close() — both never raise:

- PiperSpeaker: Piper, an open-source offline neural voice (optional `voice` extra:
  piper-tts + sounddevice), the same on every OS. Plays through one continuous audio
  stream it feeds itself, which is what makes pausing mid-sentence exact.
- WindowsSpeaker: Windows' built-in System.Speech, the fallback when Piper isn't installed.

make_speaker() picks Piper when it's installed."""
from __future__ import annotations
import base64
import math
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from itertools import count
from pathlib import Path

STANDARD_WORD_CHARS = 5          # "words per minute" counts 5 characters (incl. space) as a word
MIN_WPM = 10.0
DEFAULT_WPM = 30.0               # before there's any typing to measure
SPEECH_WPM = 150.0               # ordinary conversational speech, and roughly both engines' normal rate
SLOWEST, FASTEST = 0.5, 1.6      # how far a voice may be slowed/sped up before it sounds broken
CHUNK_MAX_WORDS = 12
PACES = {                        # Settings value -> label; see target_wpm()
    "match": "match my speed",
    "10": "10% faster than me",
    "25": "25% faster than me",
    "speech": "speech pace (150 wpm)",
}
_SENTENCE_END_RE = re.compile(r"[.!?…:;]+[\"'”’)\]]*(?=\s|$)|\n")
_WORD_RE = re.compile(r"\S+")


def target_wpm(pace: str, typing_wpm: float) -> float:
    """The voice's pace: your own speed, a little ahead of it, or plain speech pace."""
    if pace == "speech":
        return SPEECH_WPM
    push = {"10": 1.10, "25": 1.25}.get(pace, 1.0)
    return max(typing_wpm, MIN_WPM) * push


def speed_factor(wpm: float) -> float:
    """How much faster (>1) or slower (<1) than normal speech to read, clamped to what still
    sounds natural. Typing is usually far slower than speech, so the voice reads each sentence
    as slowly as is natural and then waits for you (see LessonScreen._voice_step)."""
    return max(SLOWEST, min(FASTEST, wpm / SPEECH_WPM))


def speech_chunks(text: str, max_words: int = CHUNK_MAX_WORDS) -> list[tuple[int, int]]:
    """(start, end) offsets of the pieces the voice reads: sentences (ending at . ! ? : ; … or a
    line break), with long ones — and punctuation-free word lessons — cut every max_words words."""
    chunks: list[tuple[int, int]] = []
    start = 0
    for end in [m.end() for m in _SENTENCE_END_RE.finditer(text)] + [len(text)]:
        words = list(_WORD_RE.finditer(text, start, end))
        for i in range(0, len(words), max_words):
            group = words[i:i + max_words]
            chunks.append((group[0].start(), group[-1].end()))
        start = max(start, end)
    return chunks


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
      'say'    { $s.Rate = [int]$p[1]; [void]$s.SpeakAsync($p[2]) }
      'pause'  { $s.Pause() }
      'resume' { $s.Resume() }
      'stop'   { $s.SpeakAsyncCancelAll(); $s.Resume() }
    }
  } catch {}
}
"""


def windows_rate(wpm: float) -> int:
    """System.Speech's -10..10 rate for a speed factor: each step is about 7% faster/slower."""
    return max(-10, min(10, round(math.log(speed_factor(wpm)) / math.log(1.07))))


class WindowsSpeaker:
    """Fallback voice. System.Speech gives no "finished" signal back through stdin, so busy()
    estimates the end from the text length and the speaking rate.
    shortcut: estimated sentence end, may be off by a fraction of a second; read SpeakCompleted events back over stdout if that matters."""
    status = ""

    def __init__(self) -> None:
        self.available = sys.platform == "win32" and shutil.which("powershell") is not None
        self._proc: subprocess.Popen | None = None
        self._language = ""
        self._ends_at = 0.0           # estimated monotonic time the current sentence finishes
        self._paused_at: float | None = None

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

    def set_language(self, language: str, voice: str = "") -> None:
        """Pick an installed voice for the practice language; keeps the default voice when none
        is installed for it. `voice` (a Piper voice name) doesn't apply here."""
        if language != self._language:
            self._language = language
            if self._proc is not None:
                self._send(f"voice\t{language}")

    def prepare(self, texts: list[str], wpm: float) -> None:
        pass                          # System.Speech synthesises on the fly; nothing to cache

    def speak(self, text: str, wpm: float) -> None:
        self.resume()
        rate = windows_rate(wpm)
        self._send(f"say\t{rate}\t{text}")
        words = len(text) / STANDARD_WORD_CHARS
        self._ends_at = time.monotonic() + words / (SPEECH_WPM * 1.07 ** rate) * 60

    def busy(self) -> bool:
        return self._paused_at is not None or time.monotonic() < self._ends_at

    def pause(self) -> None:
        if self._paused_at is None and self.busy():
            self._paused_at = time.monotonic()
            self._send("pause")

    def resume(self) -> None:
        if self._paused_at is not None:
            self._ends_at += time.monotonic() - self._paused_at
            self._paused_at = None
            self._send("resume")

    def stop(self) -> None:
        self._ends_at, self._paused_at = 0.0, None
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


def downloaded_voices(voice_dir: Path = VOICE_DIR) -> set[str]:
    return {p.stem for p in voice_dir.glob("*.onnx")} if voice_dir.exists() else set()


def piper_catalogue(voice_dir: Path = VOICE_DIR) -> list[dict] | None:
    """Every Piper voice, from the project's voices.json: dicts with key, language (English name),
    family (e.g. "es"), country, quality and size_mb. Kept in voice_dir so the list still opens
    offline after the first time. None if it can't be fetched and there's no saved copy."""
    import json
    cached = voice_dir / "voices.json"
    raw = None
    try:
        from piper_tts.download_voices import VOICES_JSON
        with _get_url(VOICES_JSON) as response:
            raw = response.read()
        voice_dir.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(raw)
    except Exception:
        if cached.exists():
            raw = cached.read_bytes()
    if raw is None:
        return None
    try:
        data = json.loads(raw)
        return sorted(({
            "key": key,
            "language": v["language"]["name_english"],
            "family": v["language"]["family"],
            "country": v["language"].get("country_english", ""),
            "quality": v.get("quality", ""),
            "size_mb": round(sum(f.get("size_bytes", 0) for f in v.get("files", {}).values()) / 1e6),
        } for key, v in data.items()), key=lambda v: (v["language"], v["key"]))
    except (ValueError, KeyError, TypeError):
        return None


def _get_url(url: str, timeout: float = 20):
    from urllib.request import Request, urlopen
    return urlopen(Request(url, headers={"User-Agent": "typingapp/1.0"}), timeout=timeout)


SAMPLES = {
    "en": "The quick brown fox jumps over the lazy dog.",
    "es": "El veloz murciélago hindú comía feliz cardillo y kiwi.",
    "fr": "Portez ce vieux whisky au juge blond qui fume.",
    "no": "Vår sære Zulu fra badeøya spilte jo whist og quickstep.",
}


class _Player:
    """One open audio stream we feed ourselves. Pausing just stops copying samples, so resume
    continues from the exact sample it stopped at — separate play() calls can't do that."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._audio = None            # numpy int16 array of the sentence being played
        self._pos = 0
        self._stream = None
        self._rate = 0
        self.paused = False

    def play(self, audio, rate: int) -> None:
        import sounddevice
        with self._lock:
            if self._stream is None or rate != self._rate:
                if self._stream is not None:
                    self._stream.close()
                self._stream = sounddevice.OutputStream(samplerate=rate, channels=1, dtype="int16",
                                                        callback=self._fill)
                self._stream.start()
                self._rate = rate
            self._audio, self._pos = audio, 0

    def _fill(self, outdata, frames, _time, _status) -> None:     # runs on the audio thread
        with self._lock:
            if self.paused or self._audio is None:
                outdata.fill(0)
                return
            chunk = self._audio[self._pos:self._pos + frames]
            outdata[:len(chunk), 0] = chunk
            outdata[len(chunk):] = 0
            self._pos += frames
            if self._pos >= len(self._audio):
                self._audio = None

    def busy(self) -> bool:
        with self._lock:
            return self._audio is not None

    def clear(self) -> None:
        with self._lock:
            self._audio = None

    def close(self) -> None:
        with self._lock:
            if self._stream is not None:
                self._stream.close()
                self._stream = None


class PiperSpeaker:
    """Downloading, loading and synthesising happen on one worker thread fed by a priority
    queue (load, then speak, then prepare), so the UI never waits; `status` tells the screens
    what the voice is doing. Synthesised sentences are cached per (voice, text, speed)."""

    CACHE_SIZE = 32

    def __init__(self, voice_dir: Path = VOICE_DIR) -> None:
        self.available = piper_installed()
        self.status = ""
        self._voice_dir = voice_dir
        self._current = ""
        self._voices: dict[str, object] = {}
        self._cache: OrderedDict = OrderedDict()
        self._queue: queue.PriorityQueue = queue.PriorityQueue()
        self._order = count()
        self._thread: threading.Thread | None = None
        self._player = _Player()
        self._speak_pending = False

    def _put(self, priority: int, item: tuple) -> None:
        if not self.available:
            return
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="piper-voice")
            self._thread.start()
        self._queue.put((priority, next(self._order), item))

    def set_language(self, language: str, voice: str = "") -> None:
        """Use `voice`, or the default voice for the practice language."""
        self.use_voice(voice or PIPER_VOICES.get(language, PIPER_VOICES["en"]))

    def use_voice(self, name: str) -> None:
        """Switch to any Piper voice by name, downloading it first if needed."""
        if name != self._current:
            self._current = name
            self._put(0, ("load", name))

    def prepare(self, texts: list[str], wpm: float) -> None:
        for text in texts:
            if (self._current, text, _scale(wpm)) not in self._cache:
                self._put(2, ("synth", text, _scale(wpm)))

    def speak(self, text: str, wpm: float) -> None:
        self._speak_pending = True
        self._player.paused = False
        self._put(1, ("speak", text, _scale(wpm)))

    def preview(self, name: str, text: str) -> None:
        self.stop()
        self.use_voice(name)
        self.speak(text, SPEECH_WPM)

    def busy(self) -> bool:
        return self._speak_pending or self._player.busy()

    def pause(self) -> None:
        self._player.paused = True

    def resume(self) -> None:
        self._player.paused = False

    def stop(self) -> None:
        self._drop_queued(keep_load=True)
        self._speak_pending = False
        self._player.clear()
        self._player.paused = False

    def close(self) -> None:
        if self._thread is not None:
            self.stop()
            self._queue.put((-1, next(self._order), None))
        self._player.close()

    def _drop_queued(self, keep_load: bool) -> None:
        kept = []
        while True:
            try:
                entry = self._queue.get_nowait()
            except queue.Empty:
                break
            if keep_load and entry[2] is not None and entry[2][0] == "load":
                kept.append(entry)
        for entry in kept:
            self._queue.put(entry)

    # ---- worker thread --------------------------------------------------------------------------

    def _run(self) -> None:
        while (item := self._queue.get()[2]) is not None:
            try:
                if item[0] == "load":
                    self._load(item[1])
                elif item[0] == "synth":
                    self._synth(item[1], item[2])
                elif item[0] == "speak":
                    audio = self._synth(item[1], item[2])
                    if audio is not None and self._speak_pending:
                        self._player.play(*audio)
                    self._speak_pending = False
            except Exception as error:   # a bad voice file or audio device must not kill the thread
                self._speak_pending = False
                self.status = f"⚠ voice error: {error}"

    def _load(self, name: str) -> None:
        if name in self._voices:
            return
        from piper_tts import PiperVoice
        from piper_tts.download_voices import download_voice

        model = self._voice_dir / f"{name}.onnx"
        if not model.exists():
            self.status = f"downloading voice {name} (once)…"
            self._voice_dir.mkdir(parents=True, exist_ok=True)
            # download_voice returns the voice's current name if it was renamed upstream
            model = self._voice_dir / f"{download_voice(name, self._voice_dir)}.onnx"
        self.status = f"loading voice {name}…"
        voice = PiperVoice.load(model)
        list(voice.synthesize("."))       # the first synthesis is slow (~2 s); get it out of the way
        self._voices[name] = voice
        self.status = ""

    def _synth(self, text: str, scale: float):
        """(audio, sample_rate) for `text` with the current voice, from the cache when possible;
        None while the voice is still loading."""
        key = (self._current, text, scale)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        voice = self._voices.get(self._current)
        if voice is None:
            return None
        import numpy
        from piper_tts import SynthesisConfig

        chunks = list(voice.synthesize(text, SynthesisConfig(length_scale=scale)))
        if not chunks:
            return None
        audio = numpy.frombuffer(b"".join(c.audio_int16_bytes for c in chunks), dtype=numpy.int16)
        self._cache[key] = (audio, chunks[0].sample_rate)
        while len(self._cache) > self.CACHE_SIZE:
            self._cache.popitem(last=False)
        return self._cache[key]


def _scale(wpm: float) -> float:
    """Piper's length_scale (time multiplier) for a pace, rounded so nearby paces share cache entries."""
    return round(1 / speed_factor(wpm), 1)


def make_speaker():
    """Piper when installed (open source, same on every OS), else the Windows voice."""
    return PiperSpeaker() if piper_installed() else WindowsSpeaker()
