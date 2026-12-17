from __future__ import annotations
from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Static
from textual.containers import VerticalScroll
from textual.markup import escape

from typingapp.engine.scorer import Scorer
from typingapp.engine.charts import horizontal_bar, ranked_bars
from typingapp.engine.book_text import page_info
from typingapp.screens._ui import header, key_line

RANK_COLORS = ["b $error", "$warning", "$primary", "dim"]


def _accuracy_color(accuracy: float) -> str:
    if accuracy < 80:
        return "$error"
    if accuracy < 95:
        return "$warning"
    return "$success"


class ResultsScreen(Screen):
    # Static superset covering both book-mode and regular-lesson shortcuts — Screen resolves
    # its active key bindings from the CLASS-level BINDINGS at class-definition time (before
    # any instance exists), so per-instance bindings can't vary the *set* of active keys; the
    # corresponding action_* methods below no-op when the current session doesn't apply to them.
    BINDINGS = [
        ("escape", "go_menu", "Menu"),
        ("j", "scroll_down", "Down"),
        ("k", "scroll_up", "Up"),
        ("h", "view_history", "History"),
        ("m", "go_menu", "Menu"),
        ("r", "retry_same", "Retry Same"),
        ("n", "new_lesson", "New Lesson"),
        ("c", "continue_book", "Continue Book"),
        ("l", "open_library", "Books and other sources"),
    ]

    def __init__(self, scorer: Scorer, session_id: int, book_id: str = "") -> None:
        super().__init__()
        self._scorer = scorer
        self._session_id = session_id
        self._book_id = book_id

    def compose(self) -> ComposeResult:
        s = self._scorer
        cfg = self.app.config       # type: ignore[attr-defined]
        session_bigrams = [(escape(b), n) for b, n in self._session_mistake_bigrams()]
        mistaken_words = [(escape(w), n) for w, n in s.top_mistaken_words(limit=5)]
        elapsed = int(s.elapsed_seconds)

        yield header("results")
        with VerticalScroll(id="results-scroll", classes="body"):
            yield Static(
                f"[b $accent]{s.wpm:.0f}[/] wpm   "
                f"[b {_accuracy_color(s.accuracy)}]{s.accuracy:.1f}%[/] accuracy   "
                f"[b]{elapsed // 60}:{elapsed % 60:02d}[/] time   "
                f"[b $error]{s.error_count}[/] errors",
                id="section-performance",
                classes="headline",
            )
            if self._book_id:
                yield Static("[b $primary]book[/]", classes="section")
                yield Static(escape(self._book_progress_text()), classes="dim")
                yield Static(self._book_progress_bar(), id="book-progress-chart")
            if session_bigrams:
                yield Static("[b $primary]letter pairs you missed[/]", classes="section")
                yield Static(ranked_bars(session_bigrams, colors=RANK_COLORS), id="bigram-chart")
            if mistaken_words:
                yield Static("[b $primary]words you missed[/]", classes="section")
                yield Static(ranked_bars(mistaken_words, colors=RANK_COLORS), id="word-chart")
            if not (session_bigrams or mistaken_words):
                yield Static("[b $success]No mistakes. Clean run.[/]", classes="section")
        if self._book_id:
            yield key_line(("c", "continue book"), ("l", "books and sources"), ("h", "history"), ("esc", "menu"))
        else:
            yield key_line(("r", "retry"), ("n", "new lesson"), ("h", "history"), ("esc", "menu"))

    def on_mount(self) -> None:
        self.query_one("#results-scroll").focus()

    def action_scroll_down(self) -> None:
        self.query_one("#results-scroll", VerticalScroll).scroll_down()

    def action_scroll_up(self) -> None:
        self.query_one("#results-scroll", VerticalScroll).scroll_up()

    def _book_progress_text(self) -> str:
        app = self.app       # type: ignore[attr-defined]
        book = app.storage.get_book(self._book_id)
        if book is None:
            return "This book is no longer in your library."
        offset = app.storage.fetch_book_progress(self._book_id)
        page, total_pages, pct = page_info(book["total_chars"], offset)
        return f"{book['title']} — {book['author']}  ·  page {page}/{total_pages}"

    def _book_progress_bar(self) -> str:
        app = self.app       # type: ignore[attr-defined]
        book = app.storage.get_book(self._book_id)
        if book is None:
            return ""
        offset = app.storage.fetch_book_progress(self._book_id)
        _, _, pct = page_info(book["total_chars"], offset)
        return horizontal_bar("Progress", pct, 100.0, value_fmt="{:.0f}%", color="$primary")

    def _session_mistake_bigrams(self, limit: int = 5) -> list[tuple[str, int]]:
        counts: dict[str, int] = {}
        for ks in self._scorer.keystrokes:
            if ks.bigram and not ks.correct:
                counts[ks.bigram] = counts.get(ks.bigram, 0) + 1
        return sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:limit]

    def action_go_menu(self) -> None:
        from typingapp.screens.menu import MenuScreen
        self.app.switch_screen(MenuScreen())

    def action_retry_same(self) -> None:
        if self._book_id:
            return  # book sessions use Continue Book (C) / My Books (L) instead
        from typingapp.screens.lesson import LessonScreen
        self.app.switch_screen(LessonScreen())

    def action_new_lesson(self) -> None:
        if self._book_id:
            return
        from typingapp.screens.lesson import LessonScreen
        self.app.switch_screen(LessonScreen())

    def action_continue_book(self) -> None:
        if not self._book_id:
            return  # non-book sessions use Retry Same (R) / New Lesson (N) instead
        from typingapp.screens.lesson import LessonScreen
        self.app.switch_screen(LessonScreen())

    def action_open_library(self) -> None:
        if not self._book_id:
            return
        from typingapp.screens.library import LibraryScreen
        self.app.switch_screen(LibraryScreen())

    def action_view_history(self) -> None:
        from typingapp.screens.history import HistoryScreen
        self.app.push_screen(HistoryScreen())
