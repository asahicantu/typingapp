"""Work with the read-aloud voices from the command line.

The app speaks with Piper (open-source, offline) when it's installed, and with
the Windows built-in voice otherwise. Piper voices live in ~/.typingapp/voices;
each is a ~20-120 MB model downloaded once. This tool lets you look at them,
fetch them ahead of time, and hear them, without opening the app.

Commands:
    engine                  which speech engine the app will use, and why
    list [--lang es|all]    the voice catalogue; ✓ = downloaded, ● = default for its language
    download NAME...        download voices now (e.g. es_MX-ald-x_low)
    say TEXT [--voice NAME | --lang es] [--wpm 60]
                            read TEXT a sentence at a time at a typing pace, like a lesson does

Examples:
    python tools/voice.py list --lang no
    python tools/voice.py download fr_FR-siwis-medium
    python tools/voice.py say "hola, ¿qué tal?" --lang es --wpm 40
"""
from __future__ import annotations
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from typingapp.engine import tts   # noqa: E402


def cmd_engine(args) -> None:
    if tts.piper_installed():
        print("Piper (open-source). Voices folder:", tts.VOICE_DIR)
        print("Downloaded:", ", ".join(sorted(tts.downloaded_voices())) or "(none yet)")
    elif tts.WindowsSpeaker().available:
        print("Windows built-in voice (Piper is not installed: pip install -e .[voice])")
    else:
        print("No speech engine: install Piper with  pip install -e .[voice]")


def cmd_list(args) -> None:
    catalogue = tts.piper_catalogue()
    if catalogue is None:
        sys.exit("Couldn't download the voice catalogue (and no saved copy yet).")
    have = tts.downloaded_voices()
    defaults = set(tts.PIPER_VOICES.values())
    shown = [v for v in catalogue if args.lang == "all" or v["family"] == args.lang]
    for v in shown:
        mark = "●" if v["key"] in defaults else "✓" if v["key"] in have else " "
        print(f"{mark} {v['key']:<34} {v['language']} ({v['country']}) · {v['quality']} · {v['size_mb']} MB")
    print(f"\n{len(shown)} voice(s).  ● default for its language   ✓ downloaded")


def wait_for(speaker: tts.PiperSpeaker, name: str, timeout: float = 300) -> bool:
    """The speaker downloads/loads on its own thread; wait here until `name` is ready, printing progress."""
    started, last = time.time(), None
    while name not in speaker._voices and time.time() - started < timeout:
        if speaker.status != last:
            last = speaker.status
            if last:
                print(" ", last)
        time.sleep(0.1)
    return name in speaker._voices


def cmd_download(args) -> None:
    speaker = tts.PiperSpeaker()
    if not speaker.available:
        sys.exit("Piper is not installed: pip install -e .[voice]")
    for name in args.names:
        speaker.use_voice(name)
        print(name, "ready" if wait_for(speaker, name) else f"FAILED ({speaker.status})")
    speaker.close()


def cmd_say(args) -> None:
    speaker = tts.make_speaker()
    if not speaker.available:
        sys.exit("No speech engine available.")
    speaker.set_language(args.lang, args.voice)
    if isinstance(speaker, tts.PiperSpeaker):
        wait_for(speaker, speaker._current)
    else:
        time.sleep(3)                       # the Windows voice's PowerShell takes a few seconds to start
    pieces = [args.text[a:b] for a, b in tts.speech_chunks(args.text)]
    for i, piece in enumerate(pieces):      # the same way a lesson reads: a sentence at a time
        speaker.prepare(pieces[i + 1:i + 3], args.wpm)
        speaker.speak(piece, args.wpm)
        time.sleep(0.3)
        while speaker.busy():
            time.sleep(0.05)
    if not isinstance(speaker, tts.PiperSpeaker):
        time.sleep(len(args.text) / 12)     # the Windows voice can't say when it's done; roughly its length
    time.sleep(1)
    speaker.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("engine", help="which speech engine the app will use").set_defaults(run=cmd_engine)
    p = commands.add_parser("list", help="show the Piper voice catalogue")
    p.add_argument("--lang", default="all", help='language family like "es", or "all" (default)')
    p.set_defaults(run=cmd_list)
    p = commands.add_parser("download", help="download Piper voices by name")
    p.add_argument("names", nargs="+", metavar="NAME")
    p.set_defaults(run=cmd_download)
    p = commands.add_parser("say", help="read text a sentence at a time at a typing pace")
    p.add_argument("text")
    p.add_argument("--lang", default="en", choices=["en", "es", "fr", "no"])
    p.add_argument("--voice", default="", help="a Piper voice name (default: the language's default voice)")
    p.add_argument("--wpm", type=float, default=60, help="pace in words per minute (default: 60)")
    p.set_defaults(run=cmd_say)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
