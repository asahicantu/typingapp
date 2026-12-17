from types import SimpleNamespace
from unittest.mock import patch

from typingapp.engine import book_sources as bs
from typingapp.engine.book_text import fetch_book_text

CFG = SimpleNamespace(language="no", epub_folder="")


def test_wiki_extract_headings_become_markup_and_reference_sections_are_dropped():
    extract = ("Intro  text.\n\n\n== History ==\nOld  days.\n\n=== Early ===\nFirst.\n\n"
               "== See also ==\nOther page\n")
    text = bs.wiki_extract_to_text(extract)
    assert text == "Intro text.\n\n# History\n\nOld days.\n\n# Early\n\nFirst."


def test_wikipedia_search_uses_practice_language_and_builds_stable_ids():
    data = {"query": {"search": [{"title": "Skrivemaskin", "pageid": 42}]}}
    with patch.object(bs, "_wiki_api", return_value=data) as api:
        results = bs._wikipedia_search("skrivemaskin", CFG)
    assert api.call_args[0][0] == "no"
    assert results == [{"book_id": "wikipedia:no:42", "source": "wikipedia", "title": "Skrivemaskin",
                        "author": "Wikipedia (no)", "lang": "no", "pageid": 42}]


def test_wikipedia_failure_returns_none_not_raise():
    with patch.object(bs, "_wiki_api", return_value=None):
        assert bs._wikipedia_search("x", CFG) is None
        assert bs._wikipedia_fetch({"lang": "en", "pageid": 1}) is None


def test_url_html_page_becomes_heading_and_paragraph_text():
    html = b"<html><head><title>My  Page</title></head><body><h1>Hi</h1><p>One.</p><p>Two.</p></body></html>"
    with patch.object(bs, "_read", return_value=(html, "text/html")):
        results = bs._url_search("example.org/x", CFG)
    assert results[0]["title"] == "My Page"
    assert results[0]["url"] == "https://example.org/x"      # scheme added when missing
    assert fetch_book_text(results[0]) == "# Hi\n\nOne.\n\nTwo."  # no second download


def test_url_plain_text_and_unreachable_url():
    with patch.object(bs, "_read", return_value=(b"Line one.\n\nLine two.", "text/plain")):
        assert bs._url_text("https://x.org/book.txt") == ("book.txt", "Line one.\n\nLine two.")
    with patch.object(bs, "_read", return_value=None):
        assert bs._url_search("https://nowhere.invalid", CFG) is None


def test_every_source_key_is_unique_and_fetch_dispatches_by_source():
    assert len({s.key for s in bs.SOURCES}) == len(bs.SOURCES)
    assert fetch_book_text({"source": "no-such-source"}) is None
