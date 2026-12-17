import asyncio
from pathlib import Path
from textual.app import App

from typingapp.config import AppConfig
from typingapp.data.storage import Storage
from typingapp.engine.lesson import LessonEngine
from typingapp.engine.adaptive import AdaptiveEngine
from typingapp.engine.sound import SoundPlayer
from typingapp.screens.lesson import LessonScreen

APP_TCSS_PATH = str(Path(__file__).resolve().parent.parent / "typingapp" / "app.tcss")


def _make_app(storage):
    class TestApp(App):
        CSS_PATH = APP_TCSS_PATH

        def __init__(self):
            super().__init__()
            self.config = AppConfig(content_type="literature", selected_book_id="gutenberg:1",
                                    session_duration=600, key_sounds=False, strict_mode=True)
            self.storage = storage
            self.lesson_engine = LessonEngine()
            self.adaptive = AdaptiveEngine(current_level=1)
            self.sound = SoundPlayer()

        def on_mount(self):
            self.push_screen(LessonScreen())

    return TestApp()


def test_enter_key_types_newline_in_strict_mode(tmp_path):
    # regression: Textual delivers Enter as key="enter" with character None/"\r", never "\n",
    # so a newline in the target was untypeable and strict mode stalled forever.
    storage = Storage(tmp_path / "test.db")
    storage.upsert_book(book_id="gutenberg:1", source="gutenberg", title="T", author="A",
                        language="en", full_text="ab\n\ncd [x] more text here.",
                        cached_at="2026-07-27T10:00:00")
    app = _make_app(storage)

    async def run():
        async with app.run_test() as pilot:
            await pilot.pause()
            s = app.screen._scorer
            assert s.target.startswith("ab\n\ncd")
            await pilot.press("a", "b", "enter", "enter", "c")
            assert s.position == 5
            assert s.error_count == 0
            await pilot.press("escape")  # pause must not register as a typo
            assert s.error_count == 0 and s.position == 5

    asyncio.run(run())
    storage.close()


def test_word_boundaries_include_newlines():
    from typingapp.engine.scorer import Scorer, current_word_at
    assert current_word_at("end\nNext word", 1) == "end"
    assert current_word_at("end\nNext word", 5) == "Next"
    s = Scorer(target="end\nNext")
    s.process_key("x")
    assert s.word_errors == {"end": 1}


def test_tab_key_types_tab_without_moving_focus(tmp_path):
    storage = Storage(tmp_path / "test.db")
    storage.upsert_book(book_id="gutenberg:1", source="gutenberg", title="T", author="A",
                        language="en", full_text="a\tb and more text here.",
                        cached_at="2026-07-27T10:00:00")
    app = _make_app(storage)

    async def run():
        async with app.run_test() as pilot:
            await pilot.pause()
            focused_before = app.focused
            await pilot.press("a", "tab", "b")
            assert app.screen._scorer.position == 3
            assert app.focused is focused_before

    asyncio.run(run())
    storage.close()
