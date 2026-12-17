import asyncio
import datetime
from pathlib import Path

from textual.app import App

from typingapp.config import AppConfig
from typingapp.data.storage import Storage, SessionRecord, KeystrokeRecord
from typingapp.engine.adaptive import AdaptiveEngine
from typingapp.screens.menu import MenuScreen
from typingapp.screens.statistics import StatisticsScreen, streak, speed_chart, practice_days, weak_keys

APP_TCSS_PATH = str(Path(__file__).resolve().parent.parent / "typingapp" / "app.tcss")
TODAY = datetime.date(2026, 12, 17)


def test_streak_counts_back_from_today_or_yesterday():
    days = {"2026-12-17": 1, "2026-12-16": 2, "2026-12-14": 1}
    assert streak(days, TODAY) == 2
    assert streak({"2026-12-16": 1, "2026-12-15": 1}, TODAY) == 2   # today not done yet
    assert streak({}, TODAY) == 0


def test_speed_chart_marks_latest_and_target():
    chart = speed_chart([30, 45, 60], target=50)
    assert "50" in chart and "╌" in chart and "$accent]" in chart
    assert "no sessions" in speed_chart([], 50)


def test_practice_days_grid_is_seven_rows_of_weeks():
    lines = practice_days({"2026-12-17": 3}, TODAY, weeks=4).splitlines()
    assert len(lines) == 8                                  # 7 weekdays + legend
    assert lines[TODAY.weekday()].count("$success]■") == 1  # only today is fully shaded


def test_weak_keys_shows_bracket_literally():
    text = weak_keys([{"key": "[", "rate": 0.5}]).plain
    assert "[" in text and "50%" in text


def test_storage_totals_days_and_weak_keys(tmp_path):
    st = Storage(tmp_path / "t.db")
    now = datetime.datetime.now()
    sid = st.insert_session(SessionRecord(now.isoformat(), "words", 1, 90, 40.0, 90.0, 2, False))
    st.insert_keystrokes(sid, [KeystrokeRecord("q", "w", False, None, 0)] * 5
                         + [KeystrokeRecord("q", "q", True, None, 0)] * 15
                         + [KeystrokeRecord("a", "a", True, None, 0)] * 20)
    assert st.fetch_totals()["total"] == 1 and st.fetch_totals()["seconds"] == 90
    assert st.fetch_sessions_per_day() == {now.date().isoformat(): 1}
    weak = st.fetch_weak_keys()
    assert weak[0]["key"] == "q" and weak[0]["rate"] == 0.25
    st.close()


def test_menu_t_opens_statistics(tmp_path):
    storage = Storage(tmp_path / "t.db")

    class TestApp(App):
        CSS_PATH = APP_TCSS_PATH

        def __init__(self):
            super().__init__()
            self.config = AppConfig()
            self.storage = storage
            self.adaptive = AdaptiveEngine(current_level=1)

        def on_mount(self):
            self.push_screen(MenuScreen())

    app = TestApp()
    result = {}

    async def run():
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("t")
            await pilot.pause()
            result["screen"] = type(app.screen)

    asyncio.run(run())
    storage.close()
    assert result["screen"] is StatisticsScreen


def test_type_rows_show_each_types_level_progress():
    from typingapp.screens.statistics import type_rows
    text = type_rows([{"content_type": "custom", "total": 3, "avg_wpm": 40.0, "best_wpm": 50.0,
                       "avg_accuracy": 96.0, "level": 4, "recent_best": 45.0}])
    assert "custom text" in text and "4 → 5" in text and "45/50" in text
    assert "top level" in type_rows([{"content_type": "words", "total": 1, "avg_wpm": 1.0, "best_wpm": 1.0,
                                      "avg_accuracy": 1.0, "level": 10, "recent_best": 1.0}])


def test_books_progress_marks_current_and_finished():
    from typingapp.screens.statistics import books_progress
    books = [{"book_id": "a", "title": "Done [1]", "author": "X", "total_chars": 1200, "current_offset": 1200},
             {"book_id": "b", "title": "Now", "author": "Y", "total_chars": 2400, "current_offset": 1200}]
    lines = books_progress(books, "b").plain.splitlines()
    assert lines[0].startswith("▶ Now")              # current book first
    assert lines[2].startswith("✓ Done [1]")         # finished, title kept literally
    assert "page 1/1" in lines[3]


def test_stats_by_type(tmp_path):
    st = Storage(tmp_path / "t.db")
    for i, (kind, lvl, wpm) in enumerate([("custom", 3, 30.0), ("custom", 4, 42.0), ("words", 2, 25.0)]):
        st.insert_session(SessionRecord(f"2026-12-1{i}T10:00:00", kind, lvl, 60, wpm, 95.0, 1, False))
    by = {t["content_type"]: t for t in st.fetch_stats_by_type()}
    assert by["custom"]["total"] == 2 and by["custom"]["level"] == 4 and by["custom"]["recent_best"] == 42.0
    assert by["words"]["level"] == 2
    st.close()
