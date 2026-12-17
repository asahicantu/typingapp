from __future__ import annotations
import random
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import URLError

SEARCH_URL = "https://www.gutenberg.org/ebooks/search.opds/"
TEXT_URL = "https://www.gutenberg.org/ebooks/{id}.txt.utf-8"
TIMEOUT_SECONDS = 3
# Keyword search runs on a BookSearchScreen worker thread, and gutenberg.org's search
# sometimes takes 3-6s (measured), so it gets more slack than the 3s lesson-build calls.
SEARCH_TIMEOUT_SECONDS = 10
FULL_TEXT_TIMEOUT_SECONDS = 15
USER_AGENT = "Mozilla/5.0 (compatible; typingapp/1.0; +https://github.com/)"
START_MARKER_RE = re.compile(r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*", re.IGNORECASE)
END_MARKER_RE = re.compile(r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*", re.IGNORECASE)


def _get(url: str, timeout: float):
    return urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=timeout)


@dataclass(frozen=True)
class BookMeta:
    gutenberg_id: int
    title: str
    author: str
    text_url: str


ATOM = "{http://www.w3.org/2005/Atom}"
BOOK_ID_RE = re.compile(r"/ebooks/(\d+)\.opds$")


def search_books(language: str, limit: int = 20, query: str = "") -> list[BookMeta] | None:
    """Search gutenberg.org's own OPDS catalog. Returns [] when nothing matched and
    None when the search itself failed (network/parse error) -- never raises.

    Not Gutendex: verified live (2026-12), gutendex.com answers only queries it has
    already cached (~0.1s) and hangs 40s+ on everything else (`alice`, `pride`, `al`),
    while gutenberg.org's OPDS search answers any query in under a second. Its `l.<lang>`
    query token filters language server-side."""
    terms = f"{query.strip()} l.{language}".strip()
    url = f"{SEARCH_URL}?{urlencode({'query': terms, 'sort_order': 'downloads'})}"
    try:
        with _get(url, timeout=SEARCH_TIMEOUT_SECONDS if query.strip() else TIMEOUT_SECONDS) as response:
            feed = ET.fromstring(response.read())
    except (URLError, TimeoutError, OSError, ET.ParseError):
        return None

    books: list[BookMeta] = []
    for entry in feed.iter(f"{ATOM}entry"):
        # Non-book entries ("Authors", "Subjects", "No records found.") have no /ebooks/<n>.opds id.
        match = BOOK_ID_RE.search(entry.findtext(f"{ATOM}id", ""))
        if not match:
            continue
        book_id = int(match.group(1))
        books.append(BookMeta(
            gutenberg_id=book_id,
            title=" ".join(entry.findtext(f"{ATOM}title", "Untitled").split()),
            author=(entry.findtext(f"{ATOM}content") or "Unknown").strip(),
            text_url=TEXT_URL.format(id=book_id),
        ))
        if len(books) >= limit:
            break
    return books


def fetch_excerpt(book: BookMeta, min_words: int, max_words: int) -> str | None:
    try:
        with _get(book.text_url, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read().decode("utf-8", errors="ignore")
    except (URLError, TimeoutError, OSError):
        return None

    body = _strip_boilerplate(raw)
    words = body.split()
    if len(words) < min_words:
        return None

    slice_len = min(max_words, len(words))
    max_start = len(words) - slice_len
    start = random.randint(0, max_start) if max_start > 0 else 0
    return " ".join(words[start:start + slice_len])


def fetch_full_text(book: BookMeta) -> str | None:
    try:
        with _get(book.text_url, timeout=FULL_TEXT_TIMEOUT_SECONDS) as response:
            raw = response.read().decode("utf-8", errors="ignore")
    except (URLError, TimeoutError, OSError):
        return None

    body = _strip_boilerplate(raw)
    return body if body.strip() else None


def _strip_boilerplate(raw: str) -> str:
    start_match = START_MARKER_RE.search(raw)
    end_match = END_MARKER_RE.search(raw)
    start = start_match.end() if start_match else 0
    end = end_match.start() if end_match else len(raw)
    return raw[start:end].strip()
