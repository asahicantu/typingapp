import asyncio
from pathlib import Path
from textual.app import App
from textual.widgets import Static

from typingapp.config import AppConfig
from typingapp.data.storage import Storage
from typingapp.engine.lesson import LessonEngine
from typingapp.engine.adaptive import AdaptiveEngine
from typingapp.engine.sound import SoundPlayer
from typingapp.screens.finger_guide import render, describe, render_keyboard
from typingapp.screens.lesson import LessonScreen

APP_TCSS_PATH = str(Path(__file__).resolve().parent.parent / "typingapp" / "app.tcss")


def test_description_names_hand_finger_and_key():
    assert describe("e", "en").plain.startswith("left middle presses E")
    assert "hold ⇧ shift with your right pinky" in describe("Q", "en").plain
    assert "Spanish QWERTY" in describe("ñ", "es").plain


def test_keyboard_drawing_adapts_to_language():
    assert "Ñ" in render_keyboard("a", "es")[2].plain
    assert "Ø" in render_keyboard("a", "no")[2].plain
    assert "Ñ" not in render_keyboard("a", "en")[2].plain


def test_bracket_and_backslash_keys_render_literally():
    # regression: markup strings swallowed "[" and "\" key labels
    assert " [   ] " in render("[", "en").plain
    assert "\\" in render("\\", "no").plain


def _make_app(storage, cfg):
    class TestApp(App):
        CSS_PATH = APP_TCSS_PATH

        def __init__(self):
            super().__init__()
            self.config = cfg
            self.storage = storage
            self.lesson_engine = LessonEngine()
            self.adaptive = AdaptiveEngine(current_level=1)
            self.sound = SoundPlayer()

        def on_mount(self):
            self.push_screen(LessonScreen(custom_text="hi there"))

    return TestApp()


def _guide_after(tmp_path, cfg, keys=""):
    storage = Storage(tmp_path / "test.db")
    app = _make_app(storage, cfg)
    result = {}

    async def run():
        async with app.run_test(size=(110, 40)) as pilot:
            await pilot.pause()
            await pilot.press(*keys)
            guide = app.screen.query_one("#finger-guide", Static)
            result["display"] = guide.display
            result["text"] = str(guide.content) if hasattr(guide, "content") else ""

    asyncio.run(run())
    storage.close()
    return result


def test_guide_hidden_unless_enabled(tmp_path):
    cfg = AppConfig(content_type="custom", key_sounds=False)
    assert _guide_after(tmp_path, cfg)["display"] is False


def test_guide_follows_the_cursor_and_language(tmp_path):
    cfg = AppConfig(content_type="custom", key_sounds=False, show_finger_guide=True, language="no")
    result = _guide_after(tmp_path, cfg, keys="h")
    assert result["display"] is True
    assert "right middle presses I" in result["text"]   # next key after "h" is "i"
    assert "Norwegian QWERTY" in result["text"]
