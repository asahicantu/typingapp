"""Render every screen of the app headlessly and save each one as an image.

Useful for reviewing a UI change without clicking through the app: change some
CSS or a screen, run this, open the pictures. Each screen is saved as an SVG
(how Textual exports screenshots) and, when Microsoft Edge or Google Chrome is
installed, also as a PNG.

It runs against a throwaway home folder, so your real settings, history and
books are never read or changed. The read-aloud voice is muted.

Examples:
    python tools/screenshots.py                     # every screen into ./screenshots
    python tools/screenshots.py --only menu lesson  # just those two
    python tools/screenshots.py --size 80x24        # check a small terminal
"""
from __future__ import annotations
import argparse
import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# A fresh, empty home folder BEFORE importing the app: the app reads ~/.typingapp at import time.
_HOME = tempfile.mkdtemp(prefix="typingapp-shots-")
os.environ["USERPROFILE"] = os.environ["HOME"] = _HOME
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from typingapp.app import TypingApp                       # noqa: E402
from typingapp.engine.scorer import Scorer                # noqa: E402

SCREENS = ["menu", "lesson", "finger_guide", "results", "history", "settings",
           "library", "add_source", "search_gutenberg", "custom_text", "voices"]
BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome", "chromium", "chromium-browser", "microsoft-edge",
]


class MutedVoice:
    """Stands in for the real voice so screenshots never make a sound."""
    available = True
    status = ""

    def set_language(self, language, voice=""): pass
    def use_voice(self, name): pass
    def preview(self, name, text): pass
    def speak(self, text, wpm, words=None): pass
    def allow(self, words): pass
    def prepare(self, texts, wpm): pass
    def busy(self): return False
    def pause(self): pass
    def resume(self): pass
    def stop(self): pass
    def close(self): pass


def build_screen(name: str):
    """Return the Screen object to photograph for `name` (imports are local to keep startup fast)."""
    if name in ("lesson", "finger_guide"):
        from typingapp.screens.lesson import LessonScreen
        return LessonScreen()
    if name == "results":
        from typingapp.screens.results import ResultsScreen
        scorer = Scorer(target="the quick brown fox jumps")
        scorer.start()
        for ch in "tje quick briwn fox":          # a few deliberate typos so the charts show something
            scorer.process_key(ch)
        return ResultsScreen(scorer, session_id=1)
    if name == "history":
        from typingapp.screens.history import HistoryScreen
        return HistoryScreen()
    if name == "settings":
        from typingapp.screens.settings import SettingsScreen
        return SettingsScreen()
    if name == "library":
        from typingapp.screens.library import LibraryScreen
        return LibraryScreen()
    if name == "add_source":
        from typingapp.screens.book_search import BookSourcesScreen
        return BookSourcesScreen(on_select=lambda result: None)
    if name == "search_gutenberg":
        from typingapp.screens.book_search import BookSearchScreen
        from typingapp.engine.book_sources import source_for
        return BookSearchScreen(source_for("gutenberg"), on_select=lambda result: None)
    if name == "custom_text":
        from typingapp.screens.custom_text import CustomTextScreen
        return CustomTextScreen(on_confirm=lambda text: None)
    if name == "voices":
        from typingapp.screens.voices import VoicesScreen
        return VoicesScreen("en")
    return None                                     # "menu" is already on screen at start


async def capture(names: list[str], out: Path, size: tuple[int, int]) -> list[Path]:
    app = TypingApp()
    app.voice = MutedVoice()
    app.config.key_sounds = False
    saved = []
    async with app.run_test(size=size) as pilot:
        await pilot.pause(0.3)
        for name in names:
            app.config.show_finger_guide = name == "finger_guide"
            screen = build_screen(name)
            if screen is not None:
                await app.push_screen(screen)
            await pilot.pause(1.0 if name in ("voices", "lesson", "finger_guide") else 0.4)
            if name in ("lesson", "finger_guide"):
                await pilot.press("t", "h")      # type a little so the cursor and stats move
                await pilot.pause(0.2)
            app.save_screenshot(filename=f"{name}.svg", path=str(out))
            saved.append(out / f"{name}.svg")
            if screen is not None:
                app.pop_screen()
                await pilot.pause(0.3)
    return saved


def find_browser() -> str | None:
    for candidate in BROWSERS:
        found = candidate if Path(candidate).exists() else shutil.which(candidate)
        if found:
            return found
    return None


def to_png(svg: Path, browser: str, size: tuple[int, int]) -> Path:
    """Let a headless browser draw the SVG and save what it shows as a PNG."""
    png = svg.with_suffix(".png").resolve()      # the browser resolves relative paths against its own folder
    width, height = size[0] * 13, size[1] * 26        # roughly what a terminal cell measures in the SVG
    subprocess.run([browser, "--headless", "--disable-gpu", "--hide-scrollbars",
                    f"--window-size={width},{height}", f"--screenshot={png}", svg.resolve().as_uri()],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    return png


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path("screenshots"), help="folder for the images (default: ./screenshots)")
    parser.add_argument("--only", nargs="+", choices=SCREENS, metavar="SCREEN",
                        help=f"just these screens; any of: {', '.join(SCREENS)}")
    parser.add_argument("--size", default="110x32", help="terminal size as COLUMNSxROWS (default: 110x32)")
    parser.add_argument("--no-png", action="store_true", help="only write SVG files")
    args = parser.parse_args()

    cols, rows = (int(n) for n in args.size.lower().split("x"))
    args.out.mkdir(parents=True, exist_ok=True)
    names = args.only or SCREENS
    svgs = asyncio.run(capture(names, args.out, (cols, rows)))
    browser = None if args.no_png else find_browser()
    for svg in svgs:
        print(to_png(svg, browser, (cols, rows)) if browser else svg)
    if not args.no_png and browser is None:
        print("(no Edge/Chrome found, so only SVGs were written — open them in any browser)")


if __name__ == "__main__":
    main()
