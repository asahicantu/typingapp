"""Print the finger guide (keyboard + hands + description) for some text, in the terminal.

This is the same drawing the lesson shows under the text when Settings → finger
guide is on, without its colours. Use it to check a keyboard layout after
editing typingapp/engine/keyboard_map.py: which key lights up, and which finger
the description names.

Examples:
    python tools/finger_guide.py e
    python tools/finger_guide.py "Ñ?" --lang es        # one drawing per character
    python tools/finger_guide.py "æøå" --lang no --short
"""
from __future__ import annotations
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from typingapp.screens.finger_guide import describe, render   # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("text", help='characters to show; use "\\n" for Enter and " " for space')
    parser.add_argument("--lang", default="en", choices=["en", "es", "fr", "no"], help="practice language (default: en)")
    parser.add_argument("--short", action="store_true", help="only the one-line description, no drawing")
    args = parser.parse_args()

    for char in args.text.replace("\\n", "\n"):
        print((describe if args.short else render)(char, args.lang).plain)
        if not args.short:
            print()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
