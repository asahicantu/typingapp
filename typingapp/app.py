from __future__ import annotations
from textual.app import App
from textual.theme import Theme

from typingapp.config import load_config, AppConfig
from typingapp.data.storage import Storage
from typingapp.engine.lesson import LessonEngine
from typingapp.engine.adaptive import AdaptiveEngine
from typingapp.engine.sound import SoundPlayer
from typingapp.engine.tts import make_speaker


# The one palette: app.tcss and screen markup refer to these as $primary/$accent/etc.
INK_THEME = Theme(
    name="typingapp-ink",
    primary="#5cb8f2",
    secondary="#b98cf0",
    accent="#f2b84b",
    warning="#f2b84b",
    error="#e5566b",
    success="#8cc27a",
    foreground="#e8e2d0",
    background="#0f1622",
    surface="#162031",
    panel="#1f2b40",
    dark=True,
    variables={"finger-index": "#e8a0c8"},   # the finger guide's fourth finger colour

)


class TypingApp(App):
    CSS_PATH = "app.tcss"
    TITLE = "Typing Tutor"

    def __init__(self) -> None:
        super().__init__()
        self.config: AppConfig = load_config()
        self.storage: Storage = Storage()
        self.lesson_engine: LessonEngine = LessonEngine()
        self.adaptive: AdaptiveEngine = AdaptiveEngine(
            current_level=self.config.difficulty if self.config.difficulty > 0 else 1
        )
        self.sound: SoundPlayer = SoundPlayer()
        self.voice = make_speaker()

    def on_mount(self) -> None:
        self.register_theme(INK_THEME)
        self.theme = INK_THEME.name
        from typingapp.screens.menu import MenuScreen
        self.push_screen(MenuScreen())

    def on_unmount(self) -> None:
        self.voice.close()
        self.storage.close()
