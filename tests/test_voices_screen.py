import asyncio
from pathlib import Path
from unittest.mock import patch
from textual.app import App
from textual.widgets import Input

from typingapp.config import AppConfig
from typingapp.data.storage import Storage
from typingapp.engine.adaptive import AdaptiveEngine
from typingapp.engine.lesson import LessonEngine
from typingapp.engine.sound import SoundPlayer
from typingapp.screens.lesson import LessonScreen
from typingapp.screens.voices import VoicesScreen

APP_TCSS_PATH = str(Path(__file__).resolve().parent.parent / "typingapp" / "app.tcss")
CATALOGUE = [
    {"key": "en_US-lessac-medium", "language": "English", "family": "en", "country": "United States", "quality": "medium", "size_mb": 63},
    {"key": "es_ES-davefx-medium", "language": "Spanish", "family": "es", "country": "Spain", "quality": "medium", "size_mb": 63},
    {"key": "es_MX-ald-medium", "language": "Spanish", "family": "es", "country": "Mexico", "quality": "medium", "size_mb": 63},
]


class FakePiper:
    available = True
    status = ""

    def __init__(self):
        self.used, self.previews, self.languages = [], [], []

    def use_voice(self, name):
        self.used.append(name)

    def preview(self, name, text):
        self.previews.append((name, text))

    def set_language(self, language, voice=""):
        self.languages.append((language, voice))

    def speak(self, text, wpm, words=None):
        pass

    def allow(self, words):
        pass

    def prepare(self, texts, wpm):
        pass

    def pause(self):
        pass

    def resume(self):
        pass

    def stop(self):
        pass


def _run(tmp_path, cfg, screen_factory, script):
    storage = Storage(tmp_path / "t.db")

    class TestApp(App):
        CSS_PATH = APP_TCSS_PATH

        def __init__(self):
            super().__init__()
            self.config = cfg
            self.storage = storage
            self.lesson_engine = LessonEngine()
            self.adaptive = AdaptiveEngine(current_level=1)
            self.sound = SoundPlayer()
            self.voice = FakePiper()

        def on_mount(self):
            self.push_screen(screen_factory())

    app = TestApp()

    async def run():
        with patch("typingapp.screens.voices.piper_catalogue", return_value=CATALOGUE), \
             patch("typingapp.screens.voices.downloaded_voices", return_value={"es_ES-davefx-medium"}):
            async with app.run_test() as pilot:
                await pilot.pause()
                await script(app, pilot)

    asyncio.run(run())
    storage.close()
    return app


async def _settle(pilot):
    for _ in range(20):
        await pilot.pause()


def _keys(app):
    return [v["key"] for v in app.screen._shown]


def test_lists_practice_language_voices_and_tab_shows_all(tmp_path):
    async def script(app, pilot):
        await _settle(pilot)
        assert _keys(app) == ["es_ES-davefx-medium", "es_MX-ald-medium"]
        await pilot.press("tab")
        assert len(_keys(app)) == 3
        await pilot.press(*"mex")
        assert _keys(app) == ["es_MX-ald-medium"]

    _run(tmp_path, AppConfig(language="es"), lambda: VoicesScreen("es"), script)


def test_enter_picks_and_loads_a_voice_and_p_previews_it(tmp_path):
    async def script(app, pilot):
        await _settle(pilot)
        await pilot.press("down", "down")          # into the list, second voice (Mexico)
        await pilot.press("p")
        assert app.voice.previews[0][0] == "es_MX-ald-medium"
        await pilot.press("enter")
        assert app.config.piper_voices == {"es": "es_MX-ald-medium"}
        assert app.voice.used == ["es_MX-ald-medium"]

    _run(tmp_path, AppConfig(language="es"), lambda: VoicesScreen("es"), script)


def test_ctrl_o_in_a_lesson_pauses_picks_and_resumes_with_the_new_voice(tmp_path):
    cfg = AppConfig(language="es", content_type="custom", key_sounds=False, read_aloud=True)

    async def script(app, pilot):
        await pilot.press("ctrl+o")
        await _settle(pilot)
        assert isinstance(app.screen, VoicesScreen)
        await pilot.press("down", "down", "enter", "escape")
        await _settle(pilot)
        lesson = app.screen
        assert isinstance(lesson, LessonScreen) and not lesson._paused
        assert app.voice.languages[-1] == ("es", "es_MX-ald-medium")

    _run(tmp_path, cfg, lambda: LessonScreen(custom_text="uno dos tres cuatro"), script)
