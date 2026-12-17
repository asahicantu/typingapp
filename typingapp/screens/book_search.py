from __future__ import annotations
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Input, Label, OptionList, Static
from textual.containers import Vertical
from textual.markup import escape

from typingapp.config import save_config
from typingapp.engine.epub_source import scan_epub_folder, epub_book_id
from typingapp.engine.gutenberg import search_books
from typingapp.screens._ui import KeyList, Option, header, key_line, keys, trail

SEARCH_DEBOUNCE_SECONDS = 0.4
MIN_QUERY_LENGTH = 2
MODE_LABEL = {"web": "web · gutenberg", "local": "local · epub folder"}


class BookSearchScreen(Screen):
    """Two modes, switched with Tab: `web` searches Project Gutenberg (worker thread),
    `local` lists every EPUB in `AppConfig.epub_folder` and filters as you type."""
    BINDINGS = [
        ("escape", "go_back", "Back"),
        ("down", "to_results", "Results"),
        ("slash", "to_search", "Search"),
        Binding("tab", "toggle_mode", "Mode", priority=True),
        Binding("ctrl+o", "pick_folder", "Folder", priority=True),
    ]

    def __init__(self, on_select) -> None:
        super().__init__()
        self._on_select = on_select
        self._results: list[dict] = []
        self._current_query: str = ""
        self._mode = "web"
        self._local_books: list[dict] = []

    def compose(self) -> ComposeResult:
        yield header("books", "find", MODE_LABEL[self._mode])
        with Vertical(classes="body"):
            yield Input(placeholder="folder with .epub files, e.g. ~/Books", id="folder-input", classes="prompt")
            yield Input(placeholder="title or author…", id="search-input", classes="prompt")
            yield Label("", id="search-status", classes="dim")
            yield Label("", id="epub-warning", classes="warn")
            yield KeyList(id="results-list")
        yield key_line(id="search-keys")

    def on_mount(self) -> None:
        self.query_one("#folder-input", Input).display = False
        self.query_one("#search-input", Input).focus()
        self._apply_mode()

    def _apply_mode(self) -> None:
        self.query_one(".crumbs", Static).update(trail("books", "find", MODE_LABEL[self._mode]))
        if self._mode == "web":
            pairs = [("type", "search"), ("↓", "results"), ("enter", "pick"), ("tab", "local"), ("esc", "back")]
            self.query_one("#epub-warning", Label).update("")
        else:
            pairs = [("type", "filter"), ("↓", "results"), ("enter", "pick"),
                     ("^o", "folder"), ("tab", "web"), ("esc", "back")]
            self._scan_local()
        self.query_one("#search-keys", Static).update(keys(*pairs))
        self._run_search(self.query_one("#search-input", Input).value)
        if self._mode == "local" and not self.app.config.epub_folder:   # type: ignore[attr-defined]
            self.action_pick_folder()

    def action_toggle_mode(self) -> None:
        if self.query_one("#folder-input", Input).display:
            return
        self._mode = "local" if self._mode == "web" else "web"
        self._apply_mode()

    # ---- local folder -------------------------------------------------

    def _scan_local(self) -> None:
        folder = self.app.config.epub_folder    # type: ignore[attr-defined]
        self._local_books = [
            {"book_id": epub_book_id(m.path), "source": "epub", "title": m.title, "author": m.author, "path": m.path}
            for m in scan_epub_folder(folder)
        ]
        warning = self.query_one("#epub-warning", Label)
        if not folder:
            warning.update("No folder chosen yet — press ctrl+o to pick one.")
        elif not self._local_books:
            warning.update(escape(f"⚠ No .epub files found in {folder}"))
        else:
            warning.update(escape(f"{len(self._local_books)} book(s) in {folder}"))

    def action_pick_folder(self) -> None:
        if self._mode != "local":
            return
        field = self.query_one("#folder-input", Input)
        field.value = self.app.config.epub_folder   # type: ignore[attr-defined]
        field.display = True
        field.focus()

    def _close_folder_prompt(self) -> None:
        self.query_one("#folder-input", Input).display = False
        self.query_one("#search-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "folder-input":
            return
        cfg = self.app.config       # type: ignore[attr-defined]
        cfg.epub_folder = event.value.strip()
        save_config(cfg)
        self._close_folder_prompt()
        self._apply_mode()

    # ---- searching ----------------------------------------------------

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "search-input":
            return
        if self._mode == "local":
            self._run_search(event.value)  # local filtering is instant, no debounce needed
            return
        query = event.value
        self.set_timer(SEARCH_DEBOUNCE_SECONDS, lambda: self._maybe_search(query))

    def _maybe_search(self, query: str) -> None:
        current = self.query_one("#search-input", Input).value
        if current != query or self._mode != "web":
            return  # a newer keystroke (or a mode switch) already superseded this debounced search
        self._run_search(query)

    def _run_search(self, query: str) -> None:
        self._current_query = query
        status = self.query_one("#search-status", Label)
        needle = query.strip().lower()

        if self._mode == "local":
            self._results = [b for b in self._local_books
                             if needle in b["title"].lower() or needle in b["author"].lower()]
            self._render_results()
            status.update(f"{len(self._results)} match(es)" if needle and self._local_books else "")
            return

        if len(needle) < MIN_QUERY_LENGTH:
            self._results = []
            self._render_results()
            status.update(f"Type at least {MIN_QUERY_LENGTH} characters to search Project Gutenberg…")
            return

        self._results = []
        self._render_results()
        status.update("🔎 Searching Project Gutenberg…")
        # A real network call (up to a few seconds) — run it in a background thread so it
        # never freezes the UI, and let a newer search cancel it.
        self._search_gutenberg(query, self.app.config.language)    # type: ignore[attr-defined]

    @work(exclusive=True, thread=True, group="gutenberg-search")
    def _search_gutenberg(self, query: str, language: str) -> None:
        books = search_books(language=language, limit=20, query=query)
        self.app.call_from_thread(self._on_gutenberg_results, query, books)

    def _on_gutenberg_results(self, query: str, books: list | None) -> None:
        if query != self._current_query or self._mode != "web":
            return  # a newer search or a mode switch superseded this one; discard stale results
        status = self.query_one("#search-status", Label)
        if books is None:
            status.update("⚠ Couldn't reach Project Gutenberg — check your connection and try again")
        elif not books:
            status.update(escape(f"No books on Project Gutenberg match “{query.strip()}”"))
        else:
            status.update(f"Found {len(books)} book(s) on Project Gutenberg")
        self._results = [{
            "book_id": f"gutenberg:{book.gutenberg_id}", "source": "gutenberg",
            "title": book.title, "author": book.author, "text_url": book.text_url,
        } for book in books or []]
        self._render_results()

    def _render_results(self) -> None:
        olist = self.query_one("#results-list", KeyList)
        olist.clear_options()
        for result in self._results:
            olist.add_option(Option(
                f"[b]{escape(result['title'])}[/] [dim]— {escape(result['author'])} · {result['source']}[/]"
            ))
        if self._results:
            olist.highlighted = 0

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        index = event.option_index
        if index >= len(self._results):
            return
        self._on_select(self._results[index])

    def action_to_results(self) -> None:
        if self._results and self.query_one("#search-input", Input).has_focus:
            self.query_one("#results-list", KeyList).focus()

    def action_to_search(self) -> None:
        self.query_one("#search-input", Input).focus()

    def action_go_back(self) -> None:
        if self.query_one("#folder-input", Input).display:
            self._close_folder_prompt()
            return
        self.app.pop_screen()
