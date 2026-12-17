from __future__ import annotations
from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import TextArea, Label
from textual.containers import Vertical

from typingapp.screens._ui import header, key_line


class CustomTextScreen(Screen):
    BINDINGS = [("escape", "go_back", "Back"), ("ctrl+s", "confirm", "Start")]

    def __init__(self, on_confirm) -> None:
        super().__init__()
        self._on_confirm = on_confirm

    def compose(self) -> ComposeResult:
        yield header("custom text")
        with Vertical(classes="body"):
            yield Label("Paste or type the text you want to practise.", classes="dim")
            yield TextArea(id="custom-input")
            yield Label("", id="error-label", classes="warn")
        yield key_line(("ctrl+s", "start"), ("esc", "cancel"))

    def on_mount(self) -> None:
        self.query_one("#custom-input", TextArea).focus()

    def action_confirm(self) -> None:
        text = self.query_one("#custom-input", TextArea).text.strip()
        if not text:
            self.query_one("#error-label", Label).update("Please enter some text first.")
            return
        self._on_confirm(text)

    def action_go_back(self) -> None:
        self.app.pop_screen()
