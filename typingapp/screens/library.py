from __future__ import annotations
import datetime
from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Label, OptionList
from textual.containers import Vertical
from textual.markup import escape

from typingapp.config import save_config
from typingapp.engine.book_text import page_info, fetch_and_cache_book
from typingapp.screens._ui import KeyList, Option, header, key_line

SOURCE_LABEL = {"gutenberg": "gutenberg", "epub": "epub"}
BAR_WIDTH = 12


def _progress_bar(pct: float) -> str:
    filled = round(pct / 100 * BAR_WIDTH)
    return f"[$primary]{'━' * filled}[/][dim]{'━' * (BAR_WIDTH - filled)}[/]"


class LibraryScreen(Screen):
    BINDINGS = [
        ("escape", "go_back", "Back"),
        ("d", "delete_selected", "Delete"),
        ("slash,f,a", "browse", "Add new source"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._books: list[dict] = []

    def compose(self) -> ComposeResult:
        yield header("books and other sources")
        with Vertical(classes="body"):
            yield Label("", id="library-status", classes="dim")
            yield KeyList(id="library-list")
        yield key_line(("↑↓", "move"), ("enter", "read"), ("d", "delete"), ("/", "add new source"), ("esc", "back"))

    def on_mount(self) -> None:
        self._reload()

    def on_screen_resume(self) -> None:
        self._reload()

    def _reload(self) -> None:
        app = self.app       # type: ignore[attr-defined]
        self._books = app.storage.list_books_with_progress(limit=100)
        self._render_books()

    def _render_books(self) -> None:
        olist = self.query_one("#library-list", KeyList)
        olist.clear_options()
        status = self.query_one("#library-status", Label)
        if not self._books:
            status.update("No books yet — press / to add one from a folder, Project Gutenberg, Wikipedia or a web address.")
            return
        status.update(f"{len(self._books)} book(s)")
        current = self.app.config.selected_book_id      # type: ignore[attr-defined]
        for book in self._books:
            page, total_pages, pct = page_info(book["total_chars"], book["current_offset"])
            mark = "[b $accent]●[/]" if book["book_id"] == current else " "
            olist.add_option(Option(
                f"{mark} [b]{escape(book['title'])}[/] [dim]— {escape(book['author'])}[/]\n"
                f"  {_progress_bar(pct)} {pct:3.0f}%  [dim]page {page}/{total_pages} · "
                f"{SOURCE_LABEL.get(book['source'], book['source'])}[/]"
            ))
        olist.highlighted = 0

    def _selected_book(self) -> dict | None:
        index = self.query_one("#library-list", KeyList).highlighted
        if index is None or index >= len(self._books):
            return None
        return self._books[index]

    def action_read_selected(self) -> None:
        book = self._selected_book()
        if book is None:
            return
        app = self.app       # type: ignore[attr-defined]
        app.config.content_type = "literature"
        app.config.selected_book_id = book["book_id"]
        save_config(app.config)
        from typingapp.screens.lesson import LessonScreen
        self.app.switch_screen(LessonScreen())

    def action_delete_selected(self) -> None:
        book = self._selected_book()
        if book is None:
            return
        app = self.app       # type: ignore[attr-defined]
        app.storage.delete_book(book["book_id"])
        if app.config.selected_book_id == book["book_id"]:
            app.config.selected_book_id = ""
            save_config(app.config)
        self._reload()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.action_read_selected()

    def action_browse(self) -> None:
        from typingapp.screens.book_search import BookSourcesScreen
        self.app.push_screen(BookSourcesScreen(on_select=self._pin_and_reload))

    def _pin_and_reload(self, result: dict) -> None:
        app = self.app       # type: ignore[attr-defined]
        ok = fetch_and_cache_book(app.storage, app.config.language, result, datetime.datetime.now().isoformat())
        self.app.pop_screen()  # back from BookSourcesScreen to LibraryScreen
        status = self.query_one("#library-status", Label)
        if not ok:
            status.update(escape(f"⚠ Couldn't load '{result['title']}' — try again later"))
            return
        self._reload()

    def action_go_back(self) -> None:
        self.app.pop_screen()
