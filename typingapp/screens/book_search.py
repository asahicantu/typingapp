"""Adding a book: BookSourcesScreen lists every source in engine/book_sources.SOURCES; picking one
opens BookSearchScreen for that source. Both are driven entirely by the BookSource fields, so a
new source needs no screen code."""
from __future__ import annotations
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Input, Label, OptionList
from textual.containers import Vertical
from textual.markup import escape

from typingapp.config import save_config
from typingapp.engine.book_sources import SOURCES, BookSource
from typingapp.screens._ui import KeyList, Option, header, key_line, row

SEARCH_DEBOUNCE_SECONDS = 0.4


class BookSourcesScreen(Screen):
    """The "add new source" submenu: one row per source, number keys jump straight to one."""
    BINDINGS = [("escape", "go_back", "Back")] + [(str(n), f"pick({n - 1})", "Source") for n in range(1, 10)]

    def __init__(self, on_select) -> None:
        super().__init__()
        self._on_select = on_select

    def compose(self) -> ComposeResult:
        yield header("books and other sources", "add new source")
        with Vertical(classes="body"):
            yield Label("Where should the text come from?", classes="dim")
            yield KeyList(*(Option(row(str(i + 1), s.label, s.description), id=s.key)
                            for i, s in enumerate(SOURCES)), id="sources-list")
        yield key_line(("↑↓", "move"), ("enter", "open"), (f"1-{len(SOURCES)}", "jump"), ("esc", "back"))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.action_pick(event.option_index)

    def action_pick(self, index: int) -> None:
        if index < len(SOURCES):
            self.app.push_screen(BookSearchScreen(SOURCES[index], on_select=self._picked))

    def _picked(self, result: dict) -> None:
        self.app.pop_screen()       # back to this menu; the caller's on_select pops it in turn
        self._on_select(result)

    def action_go_back(self) -> None:
        self.app.pop_screen()


class BookSearchScreen(Screen):
    """Search one source. Every search runs on a worker thread (most are network calls), and a
    newer search cancels an older one. A source with a folder_setting gets a ctrl+o folder prompt."""
    BINDINGS = [
        ("escape", "go_back", "Back"),
        ("down", "to_results", "Results"),
        ("slash", "to_search", "Search"),
        Binding("ctrl+o", "pick_folder", "Folder", priority=True),
    ]

    def __init__(self, source: BookSource, on_select) -> None:
        super().__init__()
        self._source = source
        self._on_select = on_select
        self._results: list[dict] = []
        self._current_query = ""

    def compose(self) -> ComposeResult:
        source = self._source
        yield header("books and other sources", "add new source", source.label)
        with Vertical(classes="body"):
            yield Input(placeholder="folder with .epub files, e.g. ~/Books", id="folder-input", classes="prompt")
            yield Input(placeholder=source.placeholder, id="search-input", classes="prompt")
            yield Label("", id="search-status", classes="dim")
            yield Label("", id="folder-status", classes="warn")
            yield KeyList(id="results-list")
        pairs = [("enter" if not source.live else "type", "search"), ("↓", "results"), ("enter", "pick")]
        if source.folder_setting:
            pairs.append(("^o", "folder"))
        yield key_line(*pairs, ("esc", "back"), id="search-keys")

    def on_mount(self) -> None:
        self.query_one("#folder-input", Input).display = False
        self.query_one("#search-input", Input).focus()
        if self._source.folder_setting:
            self._show_folder_status()
            if not self._folder():
                self.action_pick_folder()
                return
        self._run_search("")

    # ---- folder (sources with a folder_setting) ------------------------------------------------

    def _folder(self) -> str:
        return getattr(self.app.config, self._source.folder_setting, "")    # type: ignore[attr-defined]

    def _show_folder_status(self) -> None:
        folder = self._folder()
        self.query_one("#folder-status", Label).update(
            escape(f"folder: {folder}") if folder else "No folder chosen yet — press ctrl+o to pick one."
        )

    def action_pick_folder(self) -> None:
        if not self._source.folder_setting:
            return
        field = self.query_one("#folder-input", Input)
        field.value = self._folder()
        field.display = True
        field.focus()

    def _close_folder_prompt(self) -> None:
        self.query_one("#folder-input", Input).display = False
        self.query_one("#search-input", Input).focus()

    # ---- searching -----------------------------------------------------------------------------

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "folder-input":
            cfg = self.app.config       # type: ignore[attr-defined]
            setattr(cfg, self._source.folder_setting, event.value.strip())
            save_config(cfg)
            self._close_folder_prompt()
            self._show_folder_status()
            self._run_search(self.query_one("#search-input", Input).value)
        elif not self._source.live:
            self._run_search(event.value)
        elif self._results:
            self.query_one("#results-list", KeyList).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "search-input" or not self._source.live:
            return
        query = event.value
        self.set_timer(SEARCH_DEBOUNCE_SECONDS, lambda: self._maybe_search(query))

    def _maybe_search(self, query: str) -> None:
        if self.query_one("#search-input", Input).value == query:
            self._run_search(query)  # otherwise a newer keystroke already superseded this one

    def _run_search(self, query: str) -> None:
        self._current_query = query
        status = self.query_one("#search-status", Label)
        self._results = []
        self._render_results()
        if len(query.strip()) < self._source.min_query:
            status.update(f"Type at least {self._source.min_query} characters to search {self._source.label}…"
                          if query.strip() or self._source.live else "")
            return
        status.update(escape(f"🔎 Searching {self._source.label}…"))
        self._search(query)

    @work(exclusive=True, thread=True, group="book-search")
    def _search(self, query: str) -> None:
        results = self._source.search(query, self.app.config)      # type: ignore[attr-defined]
        self.app.call_from_thread(self._on_results, query, results)

    def _on_results(self, query: str, results: list[dict] | None) -> None:
        if query != self._current_query:
            return  # a newer search superseded this one; discard stale results
        status = self.query_one("#search-status", Label)
        label = self._source.label
        if results is None:
            if self._source.folder_setting and not self._folder():
                status.update("")
            else:
                status.update(escape(f"⚠ Couldn't reach {label} — check the address or your connection"))
        elif not results:
            status.update(escape(f"Nothing in {label} matches “{query.strip()}”" if query.strip()
                                 else f"Nothing found in {label}"))
        else:
            status.update(escape(f"Found {len(results)} in {label}"))
        self._results = results or []
        self._render_results()

    def _render_results(self) -> None:
        olist = self.query_one("#results-list", KeyList)
        olist.clear_options()
        for result in self._results:
            olist.add_option(Option(f"[b]{escape(result['title'])}[/] [dim]— {escape(result['author'])}[/]"))
        if self._results:
            olist.highlighted = 0

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_index < len(self._results):
            self._on_select(self._results[event.option_index])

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
