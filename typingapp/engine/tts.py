"""Read-aloud voice for lessons: speaks the text one word at a time at a typing pace.

Pacing is ours, not the speech engine's: LessonScreen schedules each word `word_seconds()`
after the last, so the voice runs at an exact words-per-minute no matter how fast the engine
talks. Speech itself goes through Windows' built-in System.Speech, driven by one long-lived
PowerShell process fed over stdin (starting PowerShell takes seconds, so one per word is far
too slow). Like SoundPlayer, it never raises and quietly does nothing off Windows."""
from __future__ import annotations
import base64
import shutil
import subprocess
import sys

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


class Speaker:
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
