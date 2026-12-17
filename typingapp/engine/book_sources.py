"""Where books can come from. Each BookSource says how to search it and how to fetch a picked
result's full text; the "add new source" menu and the search screen are built from SOURCES, so a
new source is one more BookSource in that list and nothing else.

Contract (same as gutenberg.py / epub_source.py): search and fetch never raise. search returns
None when the search itself failed (network, bad folder…) and [] when it worked but found
nothing. Both run on a worker thread, so blocking I/O is fine. A result is a dict with at least
book_id, source (= the BookSource key), title and author; anything else is the source's own."""
from __future__ import annotations
import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from typing import Callable
from urllib.error import URLError
from urllib.parse import urlencode, urlparse

from typingapp.engine import gutenberg
from typingapp.engine.book_text import normalize_gutenberg_text
from typingapp.engine.epub_source import (
    epub_book_id, epub_to_flat_text, html_to_text, parse_epub, scan_epub_folder,
)

FETCH_TIMEOUT_SECONDS = 15
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
WIKI_HEADING_RE = re.compile(r"^(=+)\s*(.*?)\s*\1\s*$")
HTML_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class BookSource:
    key: str
    label: str
    description: str
    search: Callable[[str, object], list[dict] | None]   # (query, AppConfig) -> results
    fetch: Callable[[dict], str | None]                   # result -> full text in "# heading" markup
    placeholder: str = "title or author…"
    min_query: int = 2           # shorter queries don't search
    live: bool = True            # search as you type; False = only when Enter is pressed
    folder_setting: str = ""     # AppConfig field holding a folder the user picks with ctrl+o


def _read(url: str, timeout: float = FETCH_TIMEOUT_SECONDS) -> tuple[bytes, str] | None:
    try:
        with gutenberg._get(url, timeout) as response:
            return response.read(MAX_DOWNLOAD_BYTES), response.headers.get_content_type()
    except (URLError, TimeoutError, OSError, ValueError):
        return None


# ---- local folder ----------------------------------------------------------------------------

def _local_search(query: str, cfg) -> list[dict] | None:
    folder = cfg.epub_folder
    if not folder:
        return None
    # shortcut: rescans the folder per search (fine for ~100s of EPUBs); cache by mtime if folders get huge
    needle = query.strip().lower()
    return [
        {"book_id": epub_book_id(m.path), "source": "epub", "title": m.title, "author": m.author, "path": m.path}
        for m in scan_epub_folder(folder)
        if needle in m.title.lower() or needle in m.author.lower()
    ]


def _local_fetch(result: dict) -> str | None:
    nodes = parse_epub(result["path"])
    return epub_to_flat_text(nodes) if nodes is not None else None


# ---- Project Gutenberg -----------------------------------------------------------------------

def _gutenberg_search(query: str, cfg) -> list[dict] | None:
    books = gutenberg.search_books(language=cfg.language, limit=20, query=query)
    if books is None:
        return None
    return [{"book_id": f"gutenberg:{b.gutenberg_id}", "source": "gutenberg",
             "title": b.title, "author": b.author, "text_url": b.text_url} for b in books]


def _gutenberg_fetch(result: dict) -> str | None:
    book = gutenberg.BookMeta(
        gutenberg_id=int(result["book_id"].split(":", 1)[1]),
        title=result["title"], author=result["author"], text_url=result["text_url"],
    )
    raw = gutenberg.fetch_full_text(book)
    return normalize_gutenberg_text(raw) if raw is not None else None


# ---- Wikipedia -------------------------------------------------------------------------------

def _wiki_api(lang: str, **params) -> dict | None:
    data = _read(f"https://{lang}.wikipedia.org/w/api.php?{urlencode({**params, 'format': 'json', 'formatversion': 2})}")
    if data is None:
        return None
    try:
        return json.loads(data[0])
    except ValueError:
        return None


def _wikipedia_search(query: str, cfg) -> list[dict] | None:
    lang = cfg.language
    data = _wiki_api(lang, action="query", list="search", srsearch=query.strip(), srlimit=20)
    try:
        hits = data["query"]["search"]
    except (KeyError, TypeError):
        return None
    return [{"book_id": f"wikipedia:{lang}:{h['pageid']}", "source": "wikipedia", "title": h["title"],
             "author": f"Wikipedia ({lang})", "lang": lang, "pageid": h["pageid"]} for h in hits]


def wiki_extract_to_text(extract: str) -> str:
    """Wikipedia plain-text extracts mark sections as '== Title =='; turn those into '# Title'
    and drop the sections that are only lists of links (they read badly as typing text)."""
    out: list[str] = []
    for line in extract.split("\n"):
        heading = WIKI_HEADING_RE.match(line)
        if heading:
            out.append(f"\n# {heading.group(2)}\n")
        elif line.strip():
            out.append(" ".join(line.split()) + "\n")
    text = "\n".join(out)
    text = re.split(r"\n# (?:See also|References|External links|Further reading|Notes)\n", text)[0]
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _wikipedia_fetch(result: dict) -> str | None:
    data = _wiki_api(result["lang"], action="query", prop="extracts", explaintext=1, pageids=result["pageid"])
    try:
        extract = data["query"]["pages"][0]["extract"]
    except (KeyError, IndexError, TypeError):
        return None
    text = wiki_extract_to_text(extract)
    return text or None


# ---- any URL ---------------------------------------------------------------------------------

def _url_text(url: str) -> tuple[str, str] | None:
    """(title, text) for a web page, plain-text file or EPUB at `url`."""
    data = _read(url)
    if data is None:
        return None
    body, content_type = data
    path = urlparse(url).path
    if content_type == "application/epub+zip" or path.lower().endswith(".epub"):
        with tempfile.NamedTemporaryFile(suffix=".epub", delete=False) as tmp:
            tmp.write(body)
        try:
            nodes = parse_epub(tmp.name)
        finally:
            os.unlink(tmp.name)
        text = epub_to_flat_text(nodes) if nodes else ""
        title = os.path.basename(path) or url
    elif "html" in content_type:
        raw = body.decode("utf-8", errors="ignore")
        text = html_to_text(raw)
        match = HTML_TITLE_RE.search(raw)
        title = " ".join(match.group(1).split()) if match else url
    else:
        text = normalize_gutenberg_text(gutenberg._strip_boilerplate(body.decode("utf-8", errors="ignore")))
        title = os.path.basename(path) or url
    return (title, text) if text.strip() else None


def _url_search(query: str, cfg) -> list[dict] | None:
    url = query.strip()
    if "://" not in url:
        url = "https://" + url
    page = _url_text(url)
    if page is None:
        return None
    title, text = page
    # the text is already downloaded, so it rides along in the result and fetch doesn't refetch
    return [{"book_id": "url:" + hashlib.sha1(url.encode()).hexdigest()[:12], "source": "url",
             "title": title, "author": urlparse(url).netloc, "url": url, "text": text}]


def _url_fetch(result: dict) -> str | None:
    if result.get("text"):
        return result["text"]
    page = _url_text(result["url"])
    return page[1] if page else None


SOURCES: list[BookSource] = [
    BookSource("epub", "local folder", "EPUB files on this computer",
               _local_search, _local_fetch, placeholder="filter by title or author…",
               min_query=0, folder_setting="epub_folder"),
    BookSource("gutenberg", "Project Gutenberg", "70,000+ free public-domain books",
               _gutenberg_search, _gutenberg_fetch),
    BookSource("wikipedia", "Wikipedia", "any article, in your practice language",
               _wikipedia_search, _wikipedia_fetch, placeholder="article title or topic…"),
    BookSource("url", "web address", "type or paste a link to a page, .txt or .epub",
               _url_search, _url_fetch, placeholder="https://…", min_query=4, live=False),
]


def source_for(key: str) -> BookSource | None:
    return next((s for s in SOURCES if s.key == key), None)
