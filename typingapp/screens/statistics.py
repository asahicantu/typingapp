"""Statistics: lifetime numbers, speed per session, practice days, level progress, weak keys."""
from __future__ import annotations
import datetime

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.screen import Screen
from textual.widgets import Static

from typingapp.engine.adaptive import LEVEL_WPM_THRESHOLDS
from typingapp.engine.book_text import CONTENT_TYPE_LABELS, page_info
from typingapp.screens._ui import header, key_line
from typingapp.screens.history import _sessions_table

BLOCKS = " ▁▂▃▄▅▆▇█"
CHART_ROWS = 6
DAY_SHADES = ["$panel", "$success 40%", "$success 70%", "$success"]


def streak(days: dict[str, int], today: datetime.date) -> int:
    """Consecutive practice days ending today (or yesterday, if today isn't done yet)."""
    day = today if today.isoformat() in days else today - datetime.timedelta(days=1)
    n = 0
    while day.isoformat() in days:
        n += 1
        day -= datetime.timedelta(days=1)
    return n


def speed_chart(wpms: list[float], target: float) -> str:
    """Vertical bars, one per session, CHART_ROWS tall; the level-up target drawn as a dashed line."""
    if not wpms:
        return "[dim](no sessions yet)[/]"
    top = max(max(wpms), target) or 1
    eighths = [round(v / top * CHART_ROWS * 8) for v in wpms]
    target_row = min(CHART_ROWS - 1, int(target / top * CHART_ROWS))
    lines = []
    for r in range(CHART_ROWS - 1, -1, -1):
        cells = []
        for i, e in enumerate(eighths):
            fill = BLOCKS[max(0, min(8, e - r * 8))]
            color = "$accent" if i == len(eighths) - 1 else "$success"
            if fill == " " and r == target_row:
                cells.append("[$accent 60%]╌[/]")
            else:
                cells.append(f"[{color}]{fill}[/]")
        label = f"{target:4.0f} " if r == target_row else "     "
        lines.append(f"[dim]{label}[/]" + "".join(cells))
    lines.append(f"[dim]     oldest{' ' * max(1, len(wpms) - 11)}latest[/]")
    return "\n".join(lines)


def practice_days(days: dict[str, int], today: datetime.date, weeks: int = 12) -> str:
    """A weeks×7 grid of squares, Monday on top, shaded by how many sessions that day had."""
    start = today - datetime.timedelta(days=today.weekday() + 7 * (weeks - 1))
    lines = []
    for weekday in range(7):
        cells = []
        for w in range(weeks):
            day = start + datetime.timedelta(days=7 * w + weekday)
            if day > today:
                cells.append(" ")
                continue
            shade = DAY_SHADES[min(3, days.get(day.isoformat(), 0))]
            cells.append(f"[{shade}]■[/]")
        lines.append(" ".join(cells))
    lines.append("[dim]less[/] " + " ".join(f"[{s}]■[/]" for s in DAY_SHADES) + " [dim]more[/]")
    return "\n".join(lines)


def bar(fraction: float, width: int, color: str) -> str:
    filled = max(0, min(width, round(fraction * width)))
    return f"[{color}]{'━' * filled}[/][$panel]{'━' * (width - filled)}[/]"


def level_progress(level: int, recent_best: float, width: int = 24) -> str:
    if level >= 10:
        return f"[b $secondary]level 10[/] — top level"
    target = LEVEL_WPM_THRESHOLDS[level]
    return (f"[b $secondary]level {level} → {level + 1}[/]\n"
            f"{bar(recent_best / target, width, '$secondary')}\n"
            f"[dim]needs {target} wpm at 95% — best recent {recent_best:.0f}[/]")


def type_rows(stats: list[dict], width: int = 16) -> str:
    """One line per content type: its own numbers and its own progress to the next level."""
    if not stats:
        return "[dim](no sessions yet)[/]"
    lines = ["[dim]type               sessions  avg  best   acc   level[/]"]
    for t in stats:
        label = CONTENT_TYPE_LABELS.get(t["content_type"], t["content_type"]).lower()
        level = t["level"]
        target = LEVEL_WPM_THRESHOLDS.get(level)
        progress = (f"{level:>2} → {level + 1:<2} {bar(t['recent_best'] / target, width, '$secondary')} "
                    f"[dim]{t['recent_best']:.0f}/{target}[/]") if level < 10 and target else f"{level:>2} [dim]top level[/]"
        lines.append(f"{label:<19}{t['total']:>8}  [$success]{t['avg_wpm']:>3.0f}[/]  [$accent]{t['best_wpm']:>4.0f}[/]  "
                     f"{t['avg_accuracy']:>4.0f}%   {progress}")
    return "\n".join(lines)


def books_progress(books: list[dict], current_id: str, width: int = 20) -> Content:
    """Every book started, current one first and marked; finished books get a check."""
    # Content, not markup: book titles are outside text
    if not books:
        return Content.styled("(no books yet — press b in the menu to add one)", "dim")
    books = sorted(books, key=lambda b: b["book_id"] != current_id)
    lines = []
    for b in books:
        page, pages, pct = page_info(b["total_chars"], b["current_offset"])
        done = b["current_offset"] >= b["total_chars"]
        mark = ("▶ ", "b $accent") if b["book_id"] == current_id else ("✓ ", "b $success") if done else ("  ", "")
        filled = round(pct / 100 * width)
        lines.append(Content.assemble(
            mark, (b["title"][:34], "b" if b["book_id"] == current_id else ""), (f"  {b['author'][:24]}", "dim")))
        lines.append(Content.assemble(
            "  ", ("━" * filled, "$success" if done else "$accent"), ("━" * (width - filled), "$panel"),
            (f" {pct:3.0f}%  page {page}/{pages}", "dim")))
    return Content("\n").join(lines)


def weak_keys(keys: list[dict], width: int = 16) -> Content:
    # Content, not markup: a key label like "[" or "\\" would be read as markup
    if not keys:
        return Content.styled("(not enough typing yet)", "dim")
    lines = []
    for k in keys:
        n = round(k["rate"] * 4 * width) if k["rate"] < 0.25 else width   # 25% misses fills the bar
        lines.append(Content.assemble((f" {k['key'].upper()} ", "b on $panel"), "  ",
                                      ("━" * n, "$error"), ("━" * (width - n), "$panel"),
                                      (f" {k['rate'] * 100:3.0f}%", "$error")))
    return Content("\n").join(lines)


def _tile(label: str, value: str, color: str) -> Static:
    return Static(f"[dim]{label}[/]\n[b {color}]{value}[/]", classes="kpi")


class StatisticsScreen(Screen):
    BINDINGS = [("escape", "go_back", "Back"), ("j", "scroll_down", "Down"), ("k", "scroll_up", "Up")]

    def compose(self) -> ComposeResult:
        app = self.app          # type: ignore[attr-defined]
        storage = app.storage
        totals = storage.fetch_totals()
        books = storage.list_books_with_progress(limit=50)
        finished = sum(b["current_offset"] >= b["total_chars"] for b in books)
        days = storage.fetch_sessions_per_day()
        wpms = storage.fetch_last_n_wpm(n=40)
        today = datetime.date.today()
        level = app.adaptive.current_level
        hours, minutes = divmod(int(totals["seconds"]) // 60, 60)

        yield header("statistics")
        with VerticalScroll(id="stats-scroll", classes="body"):
            with Horizontal(id="kpis"):
                yield _tile("sessions", str(totals["total"]), "$primary")
                yield _tile("time typed", f"{hours}h {minutes:02d}m", "$foreground")
                yield _tile("avg wpm", f"{totals['avg_wpm'] or 0:.0f}", "$success")
                yield _tile("best wpm", f"{totals['best_wpm'] or 0:.0f}", "$accent")
                yield _tile("accuracy", f"{totals['avg_accuracy'] or 0:.1f}%", "$primary")
                yield _tile("streak", f"{streak(days, today)} d", "$secondary")
                yield _tile("books read", f"{finished}/{len(books)}", "$success")
            with Horizontal(classes="stats-row"):
                with Vertical(classes="stats-card wide"):
                    yield Static("[b]speed per session[/]  [dim]wpm, last 40 · ╌ level-up target[/]")
                    yield Static(speed_chart(wpms, LEVEL_WPM_THRESHOLDS.get(level, 120)), id="speed-chart")
                with Vertical(classes="stats-card"):
                    yield Static("[b]practice days[/]  [dim]12 weeks[/]")
                    yield Static(practice_days(days, today), id="practice-days")
            with Horizontal(classes="stats-row"):
                with Vertical(classes="stats-card wide"):
                    yield Static("[b]recent sessions[/]")
                    yield Static(_sessions_table(storage.fetch_recent_sessions(limit=8)), id="stats-sessions")
                with Vertical(classes="stats-card"):
                    yield Static(level_progress(level, max(wpms[-5:], default=0)), id="level-progress")
                    yield Static("\n[b]keys to practise[/]")
                    yield Static(weak_keys(storage.fetch_weak_keys()), id="weak-keys")
            with Vertical(classes="stats-card stats-row"):
                yield Static("[b]by session type[/]  [dim]each type's own level and best of its last 5[/]")
                yield Static(type_rows(storage.fetch_stats_by_type()), id="type-stats")
            with Vertical(classes="stats-card stats-row"):
                yield Static("[b]books[/]  [dim]▶ reading now · ✓ finished[/]")
                yield Static(books_progress(books, app.config.selected_book_id), id="books-progress")
        yield key_line(("↑↓", "scroll"), ("esc", "back"))

    def on_mount(self) -> None:
        self.query_one("#stats-scroll").focus()

    def action_scroll_down(self) -> None:
        self.query_one("#stats-scroll", VerticalScroll).scroll_down()

    def action_scroll_up(self) -> None:
        self.query_one("#stats-scroll", VerticalScroll).scroll_up()

    def action_go_back(self) -> None:
        self.app.pop_screen()
