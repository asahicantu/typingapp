from __future__ import annotations
from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Static
from textual.containers import VerticalScroll
from textual.markup import escape

from typingapp.engine.recommender import Recommender
from typingapp.engine.book_text import CONTENT_TYPE_LABELS
from typingapp.screens._ui import header, key_line


def _bar_chart(values: list[float], width: int = 30) -> str:
    if not values:
        return "[dim](no data yet)[/]"
    max_val = max(values) or 1
    return "\n".join(f"{v:5.0f} [$primary]{'━' * int((v / max_val) * width)}[/]" for v in values)


def _heatmap_line(bigrams: list[dict]) -> str:
    if not bigrams:
        return "[dim](no data)[/]"
    # the worst pairs first, in the error colour; the rest fade out
    return "   ".join(
        f"[{'b $error' if i < 3 else 'dim'}]{escape(b['bigram'])}[/] [dim]{b['errors']}[/]"
        for i, b in enumerate(bigrams[:8])
    )


def _sessions_table(sessions: list[dict]) -> str:
    if not sessions:
        return "[dim](no sessions yet)[/]"
    lines = ["[dim]date              content            wpm    acc[/]"]
    for s in sessions:
        content = CONTENT_TYPE_LABELS.get(s["content_type"], s["content_type"]).lower()
        lines.append(f"{s['timestamp'][:16].replace('T', ' '):<18}{content:<17}{s['wpm']:5.0f}  {s['accuracy']:5.1f}%")
    return "\n".join(lines)


def _section(title: str) -> Static:
    return Static(f"[b $primary]{title}[/]", classes="section")


class HistoryScreen(Screen):
    BINDINGS = [("escape", "go_back", "Back"), ("j", "scroll_down", "Down"), ("k", "scroll_up", "Up")]

    def compose(self) -> ComposeResult:
        app = self.app          # type: ignore[attr-defined]
        sessions = app.storage.fetch_recent_sessions(limit=30)
        wpms = app.storage.fetch_last_n_wpm(n=14)
        summary = app.storage.fetch_summary()
        bigrams = app.storage.fetch_bigram_heatmap(limit=8)
        recommendation = Recommender().recommend(sessions, bigrams=[b["bigram"] for b in bigrams])

        yield header("history")
        with VerticalScroll(id="history-scroll", classes="body"):
            yield Static(
                f"best [b $accent]{summary['best_wpm'] or 0:.0f}[/] wpm   "
                f"avg accuracy [b $success]{summary['avg_accuracy'] or 0:.1f}%[/]   "
                f"sessions [b]{summary['total']}[/]"
            )
            yield _section("next step")
            yield Static(escape(recommendation), id="rec-label")
            yield _section("wpm, last 14 sessions")
            yield Static(_bar_chart(wpms), id="wpm-chart")
            yield _section("letter pairs you miss most")
            yield Static(_heatmap_line(bigrams), id="heatmap")
            yield _section("recent sessions")
            yield Static(_sessions_table(sessions[:10]), id="sessions-table")
        yield key_line(("↑↓", "scroll"), ("esc", "back"))

    def on_mount(self) -> None:
        self.query_one("#history-scroll").focus()

    def action_scroll_down(self) -> None:
        self.query_one("#history-scroll", VerticalScroll).scroll_down()

    def action_scroll_up(self) -> None:
        self.query_one("#history-scroll", VerticalScroll).scroll_up()

    def action_go_back(self) -> None:
        self.app.pop_screen()
