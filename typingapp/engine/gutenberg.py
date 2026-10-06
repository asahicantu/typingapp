from __future__ import annotations
import json
import random
import re
from dataclasses import dataclass
from urllib.parse import quote
from urllib.request import Request, urlopen
from urllib.error import URLError

GUTENDEX_URL = "https://gutendex.com/books"
TIMEOUT_SECONDS = 3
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


def search_books(language: str, limit: int = 20, query: str = "") -> list[BookMeta]:
    # Gutendex hangs (>30s) on combined filters: `mime_type` with anything, or
    # `search` with `languages`. Send at most ONE server-side filter and apply
    # the rest client-side (plain-text format below, language here).
    if query.strip():
        url = f"{GUTENDEX_URL}/?search={quote(query.strip())}"
    else:
        url = f"{GUTENDEX_URL}/?languages={language}"
    try:
        with _get(url, timeout=TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (URLError, TimeoutError, ValueError, OSError):
        return []

    books: list[BookMeta] = []
    for entry in payload.get("results", []):
        if len(books) >= limit:
            break
        entry_languages = entry.get("languages")
        if entry_languages and language not in entry_languages:
            continue
        text_url = _find_plain_text_url(entry.get("formats", {}))
        if not text_url:
            continue
        authors = entry.get("authors") or [{"name": "Unknown"}]
        books.append(BookMeta(
            gutenberg_id=entry["id"],
            title=entry.get("title", "Untitled"),
            author=authors[0].get("name", "Unknown"),
            text_url=text_url,
        ))
    return books


def _find_plain_text_url(formats: dict) -> str | None:
    for mime, url in formats.items():
        if mime.startswith("text/plain"):
            return url
    return None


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
