"""Browse every Piper voice, preview one, and pick it for a language — downloading it if needed.
Opened from Settings → voice, or mid-lesson with ctrl+o (the lesson pauses meanwhile)."""
from __future__ import annotations
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Input, Label, OptionList, Static
from textual.containers import Vertical
from textual.markup import escape

from typingapp.config import save_config
from typingapp.engine.tts import PIPER_VOICES, SAMPLES, downloaded_voices, piper_catalogue
from typingapp.screens._ui import KeyList, Option, header, key_line, trail

LANGUAGE_NAMES = {"en": "English", "es": "Spanish", "fr": "French", "no": "Norwegian"}


class VoicesScreen(Screen):
    BINDINGS = [
        ("escape", "go_back", "Back"),
        ("down", "to_list", "List"),
        ("slash", "to_filter", "Filter"),
        ("p", "preview", "Preview"),         # only reaches here from the list: the filter keeps letters
        Binding("tab", "toggle_scope", "All languages", priority=True),
    ]

    def __init__(self, language: str) -> None:
        super().__init__()
        self._language = language
        self._all_languages = False
        self._catalogue: list[dict] = []
        self._shown: list[dict] = []

    def compose(self) -> ComposeResult:
        yield header("voices", self._scope_label())
        with Vertical(classes="body"):
            yield Input(placeholder="filter by name, country or quality…", id="voice-filter", classes="prompt")
            yield Label("Loading the voice list…", id="voice-status", classes="dim")
            yield KeyList(id="voice-list")
        yield key_line(("type", "filter"), ("↓", "list"), ("enter", "use"), ("p", "preview"),
                       ("tab", "all languages"), ("esc", "back"), id="voice-keys")

    def _speaker(self):
        speaker = getattr(self.app, "voice", None)
        return speaker if speaker is not None and hasattr(speaker, "use_voice") and speaker.available else None

    def on_mount(self) -> None:
        if self._speaker() is None:
            self.query_one("#voice-status", Label).update(
                "These voices need Piper, the open-source voice engine: pip install -e .[voice]")
        self.query_one("#voice-filter", Input).focus()
        self._load_catalogue()
        self.set_interval(0.3, self._show_speaker_status)

    @work(thread=True, exclusive=True, group="voice-catalogue")
    def _load_catalogue(self) -> None:
        catalogue = piper_catalogue()
        self.app.call_from_thread(self._on_catalogue, catalogue)

    def _on_catalogue(self, catalogue: list[dict] | None) -> None:
        if catalogue is None:
            self.query_one("#voice-status", Label).update("⚠ Couldn't download the voice list — check your connection")
            return
        self._catalogue = catalogue
        self._render_list()

    # ---- list ----------------------------------------------------------------------------------

    def _scope_label(self) -> str:
        return "all languages" if self._all_languages else LANGUAGE_NAMES.get(self._language, self._language)

    def _chosen(self, family: str) -> str:
        cfg = self.app.config       # type: ignore[attr-defined]
        return cfg.piper_voices.get(family) or PIPER_VOICES.get(family, "")

    def _render_list(self) -> None:
        needle = self.query_one("#voice-filter", Input).value.strip().lower()
        have = downloaded_voices()
        self._shown = [
            v for v in self._catalogue
            if (self._all_languages or v["family"] == self._language)
            and needle in f"{v['key']} {v['language']} {v['country']} {v['quality']}".lower()
        ]
        olist = self.query_one("#voice-list", KeyList)
        highlighted = olist.highlighted
        olist.clear_options()
        for v in self._shown:
            if v["key"] == self._chosen(v["family"]):
                mark = "[b $accent]●[/]"
            elif v["key"] in have:
                mark = "[$success]✓[/]"
            else:
                mark = "[dim]↓[/]"
            size = "" if v["key"] in have else f" · {v['size_mb']} MB"
            olist.add_option(Option(
                f"{mark} [b]{escape(v['key'])}[/] [dim]{escape(v['language'])}"
                f"{' (' + escape(v['country']) + ')' if v['country'] else ''} · {v['quality']}{size}[/]"
            ))
        if self._shown:
            olist.highlighted = min(highlighted or 0, len(self._shown) - 1)
        if self._speaker() is not None:
            self.query_one("#voice-status", Label).update(
                f"{len(self._shown)} voice(s)   [$accent]●[/] in use   [$success]✓[/] downloaded   ↓ not yet")

    def on_input_changed(self, event: Input.Changed) -> None:
        self._render_list()

    def action_toggle_scope(self) -> None:
        self._all_languages = not self._all_languages
        self.query_one(".crumbs", Static).update(trail("voices", self._scope_label()))
        self._render_list()

    # ---- using a voice --------------------------------------------------------------------------

    def _highlighted(self) -> dict | None:
        index = self.query_one("#voice-list", KeyList).highlighted
        return self._shown[index] if index is not None and index < len(self._shown) else None

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        voice = self._highlighted()
        speaker = self._speaker()
        if voice is None or speaker is None:
            return
        cfg = self.app.config       # type: ignore[attr-defined]
        cfg.piper_voices[voice["family"]] = voice["key"]
        save_config(cfg)
        if voice["family"] == self._language:
            speaker.use_voice(voice["key"])      # downloads it first if needed
        self._render_list()

    def action_preview(self) -> None:
        voice = self._highlighted()
        speaker = self._speaker()
        if voice is not None and speaker is not None:
            speaker.preview(voice["key"], SAMPLES.get(voice["family"], voice["language"]))

    def _show_speaker_status(self) -> None:
        speaker = self._speaker()
        if speaker is None:
            return
        status = speaker.status
        if status != getattr(self, "_last_status", ""):
            self._last_status = status
            if status:
                self.query_one("#voice-status", Label).update(f"🔊 {escape(status)}")
            else:
                self._render_list()           # a download finished: refresh the ✓ marks

    def action_to_list(self) -> None:
        if self._shown and self.query_one("#voice-filter", Input).has_focus:
            self.query_one("#voice-list", KeyList).focus()

    def action_to_filter(self) -> None:
        self.query_one("#voice-filter", Input).focus()

    def action_go_back(self) -> None:
        speaker = self._speaker()
        if speaker is not None:
            speaker.stop()
        self.app.pop_screen()
