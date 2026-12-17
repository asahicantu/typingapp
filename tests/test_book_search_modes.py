"""The "add new source" flow: BookSourcesScreen menu → BookSearchScreen for one source."""
import asyncio
from pathlib import Path
from unittest.mock import patch
from textual.app import App
from textual.widgets import Input, Label

from typingapp.config import AppConfig
from typingapp.data.storage import Storage
from typingapp.engine.adaptive import AdaptiveEngine
from typingapp.engine.book_sources import SOURCES
from typingapp.engine.epub_source import EpubMeta
from typingapp.engine.lesson import LessonEngine
from typingapp.engine.sound import SoundPlayer

APP_TCSS_PATH = str(Path(__file__).resolve().parent.parent / "typingapp" / "app.tcss")
LOCAL = [EpubMeta(path="/b/dracula.epub", title="Dracula", author="Bram Stoker"),
         EpubMeta(path="/b/emma.epub", title="Emma", author="Jane Austen")]
SCAN = "typingapp.engine.book_sources.scan_epub_folder"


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


def _sources_menu(picked):
    from typingapp.screens.book_search import BookSourcesScreen
    return lambda: BookSourcesScreen(on_select=picked.append)


def _text(app, selector):
    return str(app.screen.query_one(selector).render())


async def _settle(pilot, until):
    for _ in range(50):
        await pilot.pause()
        if until():
            return
        await asyncio.sleep(0.05)


def _run(tmp_path, factory, script, epub_folder=""):
    storage = Storage(tmp_path / "t.db")
    app = _make_app(storage, factory, epub_folder)

    async def run():
        async with app.run_test() as pilot:
            await pilot.pause()
            await script(app, pilot)

    asyncio.run(run())
    return app, storage


def test_menu_lists_every_source_and_number_keys_open_them(tmp_path):
    async def script(app, pilot):
        assert app.screen.query_one("#sources-list").option_count == len(SOURCES)
        for n, source in enumerate(SOURCES, start=1):
            with patch(SCAN, return_value=[]):
                await pilot.press(str(n))
                await pilot.pause()
                assert source.label in _text(app, ".crumbs")
                app.pop_screen()
                await pilot.pause()

    _, storage = _run(tmp_path, _sources_menu([]), script, epub_folder="")
    storage.close()


def test_local_prompts_for_folder_saves_it_lists_all_then_filters(tmp_path):
    async def script(app, pilot):
        with patch(SCAN, return_value=LOCAL) as scan:
            await pilot.press("1")
            await pilot.pause()
            folder = app.screen.query_one("#folder-input", Input)
            assert folder.display and folder.has_focus        # no folder yet → prompt opens
            await pilot.press(*"~/Books", "enter")
            results = app.screen.query_one("#results-list")
            await _settle(pilot, lambda: results.option_count == 2)
            assert app.config.epub_folder == "~/Books"
            scan.assert_called_with("~/Books")
            await pilot.press(*"aust")
            await _settle(pilot, lambda: results.option_count == 1)
            assert app.screen._results[0]["title"] == "Emma"

    _, storage = _run(tmp_path, _sources_menu([]), script)
    from typingapp.config import load_config
    assert load_config().epub_folder == "~/Books"
    storage.close()


def test_ctrl_o_changes_an_existing_folder(tmp_path):
    async def script(app, pilot):
        with patch(SCAN, return_value=LOCAL):
            await pilot.press("1")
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

    _, storage = _run(tmp_path, _sources_menu([]), script, epub_folder="/old")
    storage.close()


def test_picking_a_local_book_from_library_pins_it_and_returns_to_library(tmp_path):
    from typingapp.screens.library import LibraryScreen

    async def script(app, pilot):
        with patch(SCAN, return_value=LOCAL), \
             patch("typingapp.engine.book_sources.parse_epub", return_value=[]) as parse, \
             patch("typingapp.engine.book_sources.epub_to_flat_text", return_value="Some text."):
            await pilot.press("slash", "1")                 # library → add new source → local folder
            results = app.screen.query_one("#results-list")
            await _settle(pilot, lambda: results.option_count == 2)
            await pilot.press("down", "down", "enter")      # into the list, 2nd book, pick
            await pilot.pause()
            assert parse.call_args[0][0] == "/b/emma.epub"
            assert isinstance(app.screen, LibraryScreen)

    _, storage = _run(tmp_path, LibraryScreen, script, epub_folder="/b")
    assert storage.list_books_with_progress()[0]["title"] == "Emma"
    storage.close()


def _gutenberg_status_after(tmp_path, books):
    out = {}

    async def script(app, pilot):
        with patch("typingapp.engine.gutenberg.search_books", return_value=books):
            await pilot.press("2")
            await pilot.pause()
            await pilot.press(*"alice")
            status = app.screen.query_one("#search-status", Label)
            await _settle(pilot, lambda: "alice" in str(status.content) or "Couldn't" in str(status.content))
            out["text"] = str(status.content)

    _, storage = _run(tmp_path, _sources_menu([]), script)
    storage.close()
    return out["text"]


def test_search_failure_is_reported_differently_from_no_matches(tmp_path):
    assert "Couldn't reach" in _gutenberg_status_after(tmp_path, None)
    assert "Nothing in Project Gutenberg matches" in _gutenberg_status_after(tmp_path, [])


def test_url_source_searches_only_when_enter_is_pressed(tmp_path):
    page = ("Example page", "# Hello\n\nSome text.")

    async def script(app, pilot):
        with patch("typingapp.engine.book_sources._url_text", return_value=page) as fetch:
            await pilot.press(str(next(i for i, s in enumerate(SOURCES, 1) if s.key == "url")))
            await pilot.pause()
            await pilot.press(*"example.org/a")
            await asyncio.sleep(0.6)                       # longer than the live-search debounce
            await pilot.pause()
            fetch.assert_not_called()
            await pilot.press("enter")
            results = app.screen.query_one("#results-list")
            await _settle(pilot, lambda: results.option_count == 1)
            assert fetch.call_args[0][0] == "https://example.org/a"
            assert app.screen._results[0]["title"] == "Example page"

    _, storage = _run(tmp_path, _sources_menu([]), script)
    storage.close()
