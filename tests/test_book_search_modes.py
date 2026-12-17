"""BookSearchScreen web/local modes: Tab switches, ctrl+o picks a folder, local lists every EPUB."""
import asyncio
from pathlib import Path
from unittest.mock import patch
from textual.app import App
from textual.widgets import Input, Label, Static

from typingapp.config import AppConfig
from typingapp.data.storage import Storage
from typingapp.engine.adaptive import AdaptiveEngine
from typingapp.engine.epub_source import EpubMeta
from typingapp.engine.lesson import LessonEngine
from typingapp.engine.sound import SoundPlayer

APP_TCSS_PATH = str(Path(__file__).resolve().parent.parent / "typingapp" / "app.tcss")
LOCAL = [EpubMeta(path="/b/dracula.epub", title="Dracula", author="Bram Stoker"),
         EpubMeta(path="/b/emma.epub", title="Emma", author="Jane Austen")]


def _make_app(storage, screen_factory, epub_folder=""):
    class TestApp(App):
        CSS_PATH = APP_TCSS_PATH

        def __init__(self):
            super().__init__()
            self.config = AppConfig(epub_folder=epub_folder)
            self.storage = storage
            self.lesson_engine = LessonEngine()
            self.adaptive = AdaptiveEngine(current_level=1)
            self.sound = SoundPlayer()

        def on_mount(self):
            self.push_screen(screen_factory())

    return TestApp()


def _search_screen(picked):
    from typingapp.screens.book_search import BookSearchScreen
    return lambda: BookSearchScreen(on_select=picked.append)


def _text(app, selector):
    return str(app.screen.query_one(selector).render())


def test_tab_switches_to_local_and_prompts_for_folder_when_none_set(tmp_path):
    storage = Storage(tmp_path / "t.db")
    app = _make_app(storage, _search_screen([]))

    async def run():
        with patch("typingapp.screens.book_search.scan_epub_folder", return_value=[]):
            async with app.run_test() as pilot:
                await pilot.pause()
                assert "web" in _text(app, ".crumbs")
                await pilot.press("tab")
                await pilot.pause()
                assert "local" in _text(app, ".crumbs")
                assert "folder" in _text(app, "#search-keys")
                folder = app.screen.query_one("#folder-input", Input)
                assert folder.display and folder.has_focus
                await pilot.press("escape")       # closes the prompt, stays on the screen
                await pilot.pause()
                assert not folder.display
                await pilot.press("tab")
                await pilot.pause()
                assert "web" in _text(app, ".crumbs")

    asyncio.run(run())
    storage.close()


def test_choosing_folder_saves_it_and_lists_every_book_then_filters(tmp_path):
    storage = Storage(tmp_path / "t.db")
    app = _make_app(storage, _search_screen([]))

    async def run():
        with patch("typingapp.screens.book_search.scan_epub_folder", return_value=LOCAL) as scan:
            async with app.run_test() as pilot:
                await pilot.pause()
                await pilot.press("tab")
                await pilot.pause()
                await pilot.press(*"~/Books", "enter")
                await pilot.pause()
                assert app.config.epub_folder == "~/Books"
                scan.assert_called_with("~/Books")
                results = app.screen.query_one("#results-list")
                assert results.option_count == 2             # all books, no query needed
                assert app.screen.query_one("#search-input", Input).has_focus
                await pilot.press(*"aust")
                await pilot.pause()
                assert results.option_count == 1
                assert app.screen._results[0]["title"] == "Emma"

    asyncio.run(run())
    from typingapp.config import load_config
    assert load_config().epub_folder == "~/Books"
    storage.close()


def test_ctrl_o_changes_an_existing_folder(tmp_path):
    storage = Storage(tmp_path / "t.db")
    app = _make_app(storage, _search_screen([]), epub_folder="/old")

    async def run():
        with patch("typingapp.screens.book_search.scan_epub_folder", return_value=LOCAL):
            async with app.run_test() as pilot:
                await pilot.pause()
                await pilot.press("tab")
                await pilot.pause()
                assert not app.screen.query_one("#folder-input", Input).display  # folder already set
                await pilot.press("ctrl+o")
                await pilot.pause()
                field = app.screen.query_one("#folder-input", Input)
                assert field.display and field.value == "/old"
                field.value = "/new"
                await pilot.press("enter")
                await pilot.pause()
                assert app.config.epub_folder == "/new"

    asyncio.run(run())
    storage.close()


def test_enter_on_local_book_pins_it_through_library(tmp_path):
    from typingapp.screens.library import LibraryScreen
    storage = Storage(tmp_path / "t.db")
    app = _make_app(storage, LibraryScreen, epub_folder="/b")

    async def run():
        with patch("typingapp.screens.book_search.scan_epub_folder", return_value=LOCAL), \
             patch("typingapp.engine.book_text.fetch_book_text", return_value="Some text.") as fetch:
            async with app.run_test() as pilot:
                await pilot.pause()
                await pilot.press("slash")                     # library → find
                await pilot.pause()
                await pilot.press("tab", "down", "down", "enter")  # local, list, 2nd book, pick
                await pilot.pause()
                assert fetch.call_args[0][0]["path"] == "/b/emma.epub"
                assert isinstance(app.screen, LibraryScreen)

    asyncio.run(run())
    assert storage.get_book(storage.list_books_with_progress()[0]["book_id"])["title"] == "Emma"
    storage.close()


def _web_status_after(tmp_path, books):
    storage = Storage(tmp_path / "t.db")
    app = _make_app(storage, _search_screen([]))
    out = {}

    async def run():
        with patch("typingapp.screens.book_search.search_books", return_value=books):
            async with app.run_test() as pilot:
                await pilot.pause()
                app.screen._run_search("alice")
                status = app.screen.query_one("#search-status", Label)
                for _ in range(50):
                    await pilot.pause()
                    if "Searching" not in str(status.content):
                        break
                    await asyncio.sleep(0.05)
                out["text"] = str(status.content)

    asyncio.run(run())
    storage.close()
    return out["text"]


def test_web_search_failure_is_reported_differently_from_no_matches(tmp_path):
    assert "Couldn't reach" in _web_status_after(tmp_path, None)
    assert "No books" in _web_status_after(tmp_path, [])
