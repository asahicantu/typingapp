import asyncio
from textual.app import App

from typingapp.config import AppConfig, load_config
from typingapp.data.storage import Storage
from typingapp.engine.lesson import LessonEngine
from typingapp.engine.adaptive import AdaptiveEngine
from typingapp.engine.sound import SoundPlayer
from typingapp.screens.settings import SettingsScreen


def _make_app(storage, cfg):
    class TestApp(App):
        def __init__(self):
            super().__init__()
            self.config = cfg
            self.storage = storage
            self.lesson_engine = LessonEngine()
            self.adaptive = AdaptiveEngine(current_level=3)
            self.sound = SoundPlayer()

        def on_mount(self):
            self.push_screen(SettingsScreen())

    return TestApp()


def _run(tmp_path, cfg, script):
    storage = Storage(tmp_path / "test.db")
    app = _make_app(storage, cfg)

    async def run():
        async with app.run_test() as pilot:
            await pilot.pause()
            await script(app, pilot)

    asyncio.run(run())
    storage.close()
    return app


async def _goto(app, pilot, row_id):
    olist = app.screen.query_one("#settings-list")
    olist.highlighted = olist.get_option_index(row_id)
    await pilot.pause()


def test_arrows_cycle_values_and_save_immediately(tmp_path):
    async def script(app, pilot):
        await pilot.press("right")                       # content: words -> sentences
        await _goto(app, pilot, "session_duration")
        await pilot.press("left")                        # 60s -> 30s
        await _goto(app, pilot, "strict_mode")
        await pilot.press("enter")                       # toggle on

    app = _run(tmp_path, AppConfig(key_sounds=False), script)
    assert (app.config.content_type, app.config.session_duration, app.config.strict_mode) == ("sentences", 30, True)
    assert load_config().content_type == "sentences"     # persisted without a Save step


def test_difficulty_row_switches_between_auto_and_manual(tmp_path):
    async def script(app, pilot):
        await _goto(app, pilot, "difficulty")
        await pilot.press("right")                       # auto -> level 1 (manual)
        assert app.config.manual_difficulty and app.config.difficulty == 1
        await pilot.press("left")                        # back to auto
        assert not app.config.manual_difficulty

    _run(tmp_path, AppConfig(key_sounds=False), script)


def test_epub_folder_prompt_keeps_typed_keys_out_of_row_shortcuts(tmp_path):
    async def script(app, pilot):
        await _goto(app, pilot, "epub_folder")
        await pilot.press("enter")
        await pilot.press(*"h l j k", "enter")           # letters bound on the list must type into the prompt
        assert app.config.epub_folder == "h l j k"
        assert app.config.content_type == "words"        # nothing cycled behind the prompt

    _run(tmp_path, AppConfig(key_sounds=False), script)
