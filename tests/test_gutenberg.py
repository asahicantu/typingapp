from unittest.mock import patch, MagicMock
import urllib.error
from typingapp.engine.gutenberg import search_books, fetch_excerpt, fetch_full_text, BookMeta, USER_AGENT, TIMEOUT_SECONDS, SEARCH_TIMEOUT_SECONDS


# Trimmed real gutenberg.org OPDS search response: a non-book "Authors" entry, two books
# (one with a line break in its title), and the shape is Atom.
SAMPLE_OPDS_RESPONSE = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>https://www.gutenberg.org/ebooks/authors/search.opds/?query=pride</id><title>Authors</title>
<content type="text">3 author names match your search.</content></entry>
<entry><id>https://www.gutenberg.org/ebooks/1342.opds</id><title>Pride and Prejudice</title>
<content type="text">Jane Austen</content></entry>
<entry><id>https://www.gutenberg.org/ebooks/84.opds</id><title>Frankenstein;
Or, The Modern Prometheus</title><content type="text">Mary Wollstonecraft Shelley</content></entry>
</feed>"""

NO_RECORDS_RESPONSE = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>https://www.gutenberg.org/ebooks/search.opds/?query=zzz</id><title>No records found.</title></entry>
</feed>"""

SAMPLE_BOOK_TEXT = (
    "The Project Gutenberg eBook of Sample Book\n"
    "*** START OF THE PROJECT GUTENBERG EBOOK SAMPLE ***\n"
    + " ".join(f"word{i}" for i in range(500)) +
    "\n*** END OF THE PROJECT GUTENBERG EBOOK SAMPLE ***\n"
    "More boilerplate after the end marker."
).encode("utf-8")


def _mock_urlopen_returning(payload_bytes):
    mock_response = MagicMock()
    mock_response.read.return_value = payload_bytes
    mock_response.__enter__.return_value = mock_response
    mock_response.__exit__.return_value = False
    return mock_response


def test_search_books_parses_opds_response_and_skips_non_book_entries():
    with patch("typingapp.engine.gutenberg.urlopen", return_value=_mock_urlopen_returning(SAMPLE_OPDS_RESPONSE)):
        books = search_books(language="en", limit=20, query="pride")
    assert books == [
        BookMeta(gutenberg_id=1342, title="Pride and Prejudice", author="Jane Austen",
                 text_url="https://www.gutenberg.org/ebooks/1342.txt.utf-8"),
        BookMeta(gutenberg_id=84, title="Frankenstein; Or, The Modern Prometheus",
                 author="Mary Wollstonecraft Shelley",
                 text_url="https://www.gutenberg.org/ebooks/84.txt.utf-8"),
    ]


def test_search_books_respects_limit():
    with patch("typingapp.engine.gutenberg.urlopen", return_value=_mock_urlopen_returning(SAMPLE_OPDS_RESPONSE)):
        assert len(search_books(language="en", limit=1, query="x")) == 1


def test_search_books_no_matches_is_empty_list_not_none():
    with patch("typingapp.engine.gutenberg.urlopen", return_value=_mock_urlopen_returning(NO_RECORDS_RESPONSE)):
        assert search_books(language="en", query="zzz") == []


def test_search_books_returns_none_on_timeout():
    with patch("typingapp.engine.gutenberg.urlopen", side_effect=TimeoutError):
        assert search_books(language="en", limit=20) is None


def test_search_books_returns_none_on_network_error():
    with patch("typingapp.engine.gutenberg.urlopen", side_effect=urllib.error.URLError("down")):
        assert search_books(language="en", query="alice") is None


def test_search_books_returns_none_on_malformed_xml():
    with patch("typingapp.engine.gutenberg.urlopen", return_value=_mock_urlopen_returning(b"<html><body>")):
        assert search_books(language="en", limit=20) is None


def test_fetch_excerpt_strips_boilerplate_and_returns_slice():
    book = BookMeta(gutenberg_id=1, title="Sample", author="Someone", text_url="https://example.org/1.txt")
    with patch("typingapp.engine.gutenberg.urlopen", return_value=_mock_urlopen_returning(SAMPLE_BOOK_TEXT)):
        excerpt = fetch_excerpt(book, min_words=20, max_words=40)
    assert excerpt is not None
    assert "Project Gutenberg eBook" not in excerpt
    assert "More boilerplate" not in excerpt
    words = excerpt.split()
    assert 20 <= len(words) <= 40


def test_fetch_excerpt_returns_none_on_network_error():
    book = BookMeta(gutenberg_id=1, title="Sample", author="Someone", text_url="https://example.org/1.txt")
    with patch("typingapp.engine.gutenberg.urlopen", side_effect=urllib.error.URLError("no connection")):
        excerpt = fetch_excerpt(book, min_words=20, max_words=40)
    assert excerpt is None


def test_fetch_excerpt_returns_none_when_body_too_short():
    book = BookMeta(gutenberg_id=1, title="Sample", author="Someone", text_url="https://example.org/1.txt")
    short_text = b"*** START OF THE PROJECT GUTENBERG EBOOK ***\ntoo short\n*** END OF THE PROJECT GUTENBERG EBOOK ***"
    with patch("typingapp.engine.gutenberg.urlopen", return_value=_mock_urlopen_returning(short_text)):
        excerpt = fetch_excerpt(book, min_words=500, max_words=1000)
    assert excerpt is None


def _capture_urls(calls):
    urls = []

    def fake_urlopen(request, timeout=None):
        urls.append((request, timeout))
        return _mock_urlopen_returning(SAMPLE_OPDS_RESPONSE)

    with patch("typingapp.engine.gutenberg.urlopen", side_effect=fake_urlopen):
        for kwargs in calls:
            search_books(**kwargs)
    return urls


def test_search_books_sends_browser_like_user_agent():
    [(request, _)] = _capture_urls([{"language": "en"}])
    assert request.get_header("User-agent") == USER_AGENT


def test_search_books_queries_gutenberg_org_with_language_token():
    [(request, timeout)] = _capture_urls([{"language": "fr", "query": "pride and prejudice"}])
    assert request.full_url.startswith("https://www.gutenberg.org/ebooks/search.opds/?")
    assert "query=pride+and+prejudice+l.fr" in request.full_url
    assert timeout == SEARCH_TIMEOUT_SECONDS


def test_search_books_without_query_filters_by_language_only_with_short_timeout():
    [(request, timeout)] = _capture_urls([{"language": "es"}])
    assert "query=l.es" in request.full_url
    assert timeout == TIMEOUT_SECONDS


def test_fetch_full_text_strips_boilerplate_and_returns_whole_body():
    book = BookMeta(gutenberg_id=1, title="Sample", author="Someone", text_url="https://example.org/1.txt")
    with patch("typingapp.engine.gutenberg.urlopen", return_value=_mock_urlopen_returning(SAMPLE_BOOK_TEXT)):
        full_text = fetch_full_text(book)
    assert full_text is not None
    assert "Project Gutenberg eBook" not in full_text
    assert "More boilerplate" not in full_text
    assert len(full_text.split()) == 500


def test_fetch_full_text_returns_none_on_network_error():
    book = BookMeta(gutenberg_id=1, title="Sample", author="Someone", text_url="https://example.org/1.txt")
    with patch("typingapp.engine.gutenberg.urlopen", side_effect=urllib.error.URLError("no connection")):
        assert fetch_full_text(book) is None
