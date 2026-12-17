from __future__ import annotations
import datetime
from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Static, Input, OptionList
from textual.containers import Vertical
from textual.markup import escape
from typingapp.config import save_config
from typingapp.engine.book_text import page_info, CONTENT_TYPE_LABELS, fetch_and_cache_book
from typingapp.engine.epub_source import scan_epub_folder
from typingapp.engine.tts import PACES, PIPER_VOICES
from typingapp.screens._ui import KeyList, Option, header, key_line


def _book_display_text(app) -> str:
    cfg = app.config
    if not cfg.selected_book_id:
        return "(none — random excerpts)"
    book = app.storage.get_book(cfg.selected_book_id)
    if book is None:
        return f'⚠ "{cfg.selected_book_id}" isn\'t cached — pick one via Add new source or Books and other sources'
    offset = app.storage.fetch_book_progress(cfg.selected_book_id)
    page, total_pages, pct = page_info(book["total_chars"], offset)
    return f"{book['title']} — {book['author']}  ({pct:.0f}% · page {page}/{total_pages})"


def _book_mismatch_warning(app, content_type: str) -> str:
    if app.config.selected_book_id and content_type != "literature":
        label = CONTENT_TYPE_LABELS.get(content_type, content_type)
        return f'⚠ Content type is "{label}" — switch to "Literature" to read this book'
    return ""


def _epub_folder_status(folder: str) -> str:
    if not folder:
        return ""
    books = scan_epub_folder(folder)
    if not books:
        return f"⚠ No .epub files found in {folder}"
    return f"✓ {len(books)} EPUB file(s) found"


CONTENT_TYPES = ["words", "sentences", "random_sentences", "literature", "code", "custom"]
LANGUAGES = [("en", "English"), ("es", "Español"), ("fr", "Français"), ("no", "Norsk")]
DURATIONS = [30, 60, 120]
WORD_COUNTS = [0, 10, 15, 20, 25, 30, 40, 50, 60, 80, 100]
DIFFICULTIES = [0] + list(range(1, 11))  # 0 = auto (adaptive)
TOGGLES = {
    "strict_mode": "strict mode",
    "key_sounds": "key sounds",
    "show_live_wpm": "live wpm",
    "show_hints": "adaptive hints",
    "highlight_past_mistakes": "highlight past mistakes",
    "show_finger_guide": "finger guide (keyboard + hands)",
    "read_aloud": "read aloud",
}
# (row id, label) — None ids are section headings. Order is the on-screen order.
LAYOUT = [
    (None, "lesson"),
    ("content_type", "content"),
    ("language", "language"),
    ("session_duration", "duration"),
    ("difficulty", "difficulty"),
    ("word_count_override", "words per lesson"),
    (None, "typing"),
    ("strict_mode", TOGGLES["strict_mode"]),
    ("key_sounds", TOGGLES["key_sounds"]),
    (None, "display"),
    ("show_live_wpm", TOGGLES["show_live_wpm"]),
    ("show_hints", TOGGLES["show_hints"]),
    ("highlight_past_mistakes", TOGGLES["highlight_past_mistakes"]),
    ("show_finger_guide", TOGGLES["show_finger_guide"]),
    (None, "voice"),
    ("read_aloud", TOGGLES["read_aloud"]),
    ("voice_pace", "voice pace"),
    ("voice_name", "voice…"),
    (None, "books and other sources"),
    ("reading", "reading"),
    ("find_book", "add new source…"),
    ("library", "books and other sources…"),
    ("stop_reading", "stop reading this book"),
    ("epub_folder", "local epub folder"),
]
LABEL_WIDTH = 34
SECTION_COLORS = {"lesson": "$primary", "typing": "$accent", "display": "$secondary",
                  "voice": "$warning", "books and other sources": "$success"}
CYCLED = {"content_type", "language", "session_duration", "difficulty", "word_count_override", "voice_pace"}


def _cycle(values: list, current, step: int):
    i = values.index(current) if current in values else 0
    return values[(i + step) % len(values)]


class SettingsScreen(Screen):
    BINDINGS = [
        ("escape", "go_back", "Back"),
        ("left,h", "change(-1)", "Previous value"),
        ("right,l,space", "change(1)", "Next value"),
    ]

    def compose(self) -> ComposeResult:
        yield header("settings")
        with Vertical(classes="body"):
            yield KeyList(*self._options(), id="settings-list")
            yield Static("", id="settings-notes", classes="dim")
            yield Input(placeholder="/path/to/epub/folder", id="input-epub-folder", classes="prompt")
        yield key_line(("↑↓", "move"), ("←→", "change"), ("enter", "change / open"), ("esc", "back"))

    def on_mount(self) -> None:
        self.query_one("#input-epub-folder", Input).display = False
        self.query_one("#settings-list", KeyList).highlighted = 1
        self._refresh_notes()

    def on_screen_resume(self) -> None:
        # Books and other sources / Add new source may have changed the current book while we were underneath them.
        self._refresh()

    # ---- rendering -------------------------------------------------------------------------

    def _value(self, key: str) -> str:
        app = self.app       # type: ignore[attr-defined]
        cfg = app.config
        if key == "content_type":
            return CONTENT_TYPE_LABELS.get(cfg.content_type, cfg.content_type).lower()
        if key == "language":
            return dict(LANGUAGES).get(cfg.language, cfg.language)
        if key == "session_duration":
            return f"{cfg.session_duration}s"
        if key == "difficulty":
            return f"level {cfg.difficulty}" if cfg.manual_difficulty else f"auto (level {app.adaptive.current_level})"
        if key == "word_count_override":
            return str(cfg.word_count_override) if cfg.word_count_override else "auto"
        if key in TOGGLES:
            return "[b $background on $success] on [/]" if getattr(cfg, key) else "[$text-muted on $surface] off [/]"
        if key == "voice_pace":
            return PACES.get(cfg.voice_pace, PACES["match"])
        if key == "voice_name":
            speaker = getattr(app, "voice", None)
            if speaker is None or not hasattr(speaker, "use_voice") or not speaker.available:
                return "[dim]system voice (install Piper for more)[/]"
            return escape(cfg.piper_voices.get(cfg.language) or PIPER_VOICES.get(cfg.language, ""))
        if key == "reading":
            return escape(_book_display_text(app))
        if key == "epub_folder":
            return escape(cfg.epub_folder) if cfg.epub_folder else "[dim](not set)[/]"
        return ""

    def _prompt(self, key: str | None, label: str):
        if key is None:
            spacer = "" if label == LAYOUT[0][1] else "\n"
            return f"{spacer}[b {SECTION_COLORS[label]}]■ {label.upper()}[/]"
        value = self._value(key)
        if key in CYCLED:   # ←→ cycles these; the arrows say so
            value = f"[dim]◂[/] [b $primary]{value}[/] [dim]▸[/]"
        return f"  {label:<{LABEL_WIDTH}}{value}"

    def _options(self) -> list[Option]:
        return [Option(self._prompt(key, label), id=key, disabled=key is None) for key, label in LAYOUT]

    def _refresh(self) -> None:
        olist = self.query_one("#settings-list", KeyList)
        for key, label in LAYOUT:
            if key is not None:
                olist.replace_option_prompt(key, self._prompt(key, label))
        self._refresh_notes()

    def _refresh_notes(self) -> None:
        cfg = self.app.config       # type: ignore[attr-defined]
        notes = [n for n in (_book_mismatch_warning(self.app, cfg.content_type),
                             _epub_folder_status(cfg.epub_folder)) if n]
        self.query_one("#settings-notes", Static).update("\n".join(escape(n) for n in notes))

    # ---- interaction -----------------------------------------------------------------------

    def _highlighted_key(self) -> str | None:
        olist = self.query_one("#settings-list", KeyList)
        if olist.highlighted is None:
            return None
        return olist.get_option_at_index(olist.highlighted).id

    def action_change(self, step: int) -> None:
        key = self._highlighted_key()
        if key is not None and self._change(key, step):
            save_config(self.app.config)        # type: ignore[attr-defined]
            self._refresh()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        key = event.option.id
        if key == "find_book":
            from typingapp.screens.book_search import BookSourcesScreen
            self.app.push_screen(BookSourcesScreen(on_select=self._pin_book))
        elif key in ("library", "reading"):
            from typingapp.screens.library import LibraryScreen
            self.app.push_screen(LibraryScreen())
        elif key == "stop_reading":
            self.app.config.selected_book_id = ""       # type: ignore[attr-defined]
            save_config(self.app.config)                # type: ignore[attr-defined]
            self._refresh()
        elif key == "voice_name":
            from typingapp.screens.voices import VoicesScreen
            self.app.push_screen(VoicesScreen(self.app.config.language))   # type: ignore[attr-defined]
        elif key == "epub_folder":
            field = self.query_one("#input-epub-folder", Input)
            field.value = self.app.config.epub_folder   # type: ignore[attr-defined]
            field.display = True
            field.focus()
        else:
            self.action_change(1)

    def _change(self, key: str, step: int) -> bool:
        app = self.app       # type: ignore[attr-defined]
        cfg = app.config
        if key in TOGGLES:
            setattr(cfg, key, not getattr(cfg, key))
            if key == "key_sounds" and cfg.key_sounds:
                app.sound.play_correct()
        elif key == "content_type":
            cfg.content_type = _cycle(CONTENT_TYPES, cfg.content_type, step)
        elif key == "language":
            cfg.language = _cycle([code for code, _ in LANGUAGES], cfg.language, step)
        elif key == "session_duration":
            cfg.session_duration = _cycle(DURATIONS, cfg.session_duration, step)
        elif key == "voice_pace":
            cfg.voice_pace = _cycle(list(PACES), cfg.voice_pace, step)
        elif key == "word_count_override":
            cfg.word_count_override = _cycle(WORD_COUNTS, cfg.word_count_override, step)
        elif key == "difficulty":
            current = cfg.difficulty if cfg.manual_difficulty else 0
            new = _cycle(DIFFICULTIES, current, step)
            cfg.manual_difficulty = new != 0
            if new:
                cfg.difficulty = new
        else:
            return False
        return True

    def on_input_submitted(self, event: Input.Submitted) -> None:
        cfg = self.app.config       # type: ignore[attr-defined]
        cfg.epub_folder = event.value.strip()
        save_config(cfg)
        self._close_prompt()
        self._refresh()

    def _close_prompt(self) -> None:
        self.query_one("#input-epub-folder", Input).display = False
        self.query_one("#settings-list", KeyList).focus()

    def _pin_book(self, result: dict) -> None:
        app = self.app          # type: ignore[attr-defined]
        ok = fetch_and_cache_book(app.storage, app.config.language, result, datetime.datetime.now().isoformat())
        self.app.pop_screen()
        if not ok:
            self.query_one("#settings-notes", Static).update(
                escape(f"⚠ Couldn't load '{result['title']}' — book not cached")
            )
            return
        app.config.selected_book_id = result["book_id"]
        save_config(app.config)
        self._refresh()

    def action_go_back(self) -> None:
        if self.query_one("#input-epub-folder", Input).display:
            self._close_prompt()
            return
        self.app.pop_screen()
