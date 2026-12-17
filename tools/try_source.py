"""Try a book source live, outside the app: search it, then fetch the first result's text.

Every source in typingapp/engine/book_sources.py (local folder, Project Gutenberg,
Wikipedia, web address) is a search() plus a fetch(). This calls them directly,
so you can see what comes back, how long it takes, and what the text looks like
before it reaches a lesson. Handy when a source stops working or when you're
adding a new one.

Nothing is saved: your library is not touched.

Examples:
    python tools/try_source.py gutenberg "pride and prejudice"
    python tools/try_source.py wikipedia "touch typing" --lang no
    python tools/try_source.py url https://en.wikipedia.org/wiki/QWERTY
    python tools/try_source.py epub "" --folder ~/Books          # list a folder
"""
from __future__ import annotations
import argparse
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from typingapp.engine.book_sources import SOURCES, source_for   # noqa: E402


def main() -> None:
    keys = [s.key for s in SOURCES]
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", choices=keys, help="which source: " + ", ".join(f"{s.key} ({s.label})" for s in SOURCES))
    parser.add_argument("query", help='what to search for (for "url": the address; for "epub": a filter, "" for all)')
    parser.add_argument("--lang", default="en", choices=["en", "es", "fr", "no"], help="practice language (default: en)")
    parser.add_argument("--folder", default="", help='EPUB folder, for the "epub" source')
    parser.add_argument("--limit", type=int, default=5, help="how many results to print (default: 5)")
    parser.add_argument("--chars", type=int, default=400, help="how much of the fetched text to print (default: 400)")
    parser.add_argument("--no-fetch", action="store_true", help="only search, don't download the first result")
    args = parser.parse_args()

    source = source_for(args.source)
    config = SimpleNamespace(language=args.lang, epub_folder=args.folder)   # the two settings sources read

    started = time.time()
    results = source.search(args.query, config)
    print(f"search took {time.time() - started:.1f}s")
    if results is None:
        print("search FAILED (unreachable, bad address, or no folder) — the app shows this as a warning")
        return
    if not results:
        print("search worked but found nothing")
        return
    for result in results[:args.limit]:
        print(f"  {result['title']}  —  {result['author']}   [{result['book_id']}]")
    if args.no_fetch:
        return

    started = time.time()
    text = source.fetch(results[0])
    print(f"\nfetch of the first result took {time.time() - started:.1f}s")
    if text is None:
        print("fetch FAILED")
        return
    headings = sum(1 for line in text.splitlines() if line.startswith("# "))
    print(f"{len(text):,} characters, {headings} headings. It starts:\n")
    print(text[:args.chars])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")       # book text is full of accents; Windows consoles default to cp1252
    main()
