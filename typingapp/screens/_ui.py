"""The few building blocks every screen shares, so all screens look and navigate alike:
a breadcrumb header on top, a keyboard-only list in the middle, one key-hint line at the bottom."""
from __future__ import annotations
from textual.widgets import Static, OptionList
from textual.widgets.option_list import Option


def trail(*crumbs: str) -> str:
    return "  ›  ".join(("typing tutor", *crumbs))


def header(*crumbs: str) -> Static:
    return Static(trail(*crumbs), classes="crumbs")


def keys(*pairs: tuple[str, str]) -> str:
    return "   ".join(f"[b $accent]{k}[/] {label}" for k, label in pairs)


def key_line(*pairs: tuple[str, str], id: str | None = None) -> Static:
    return Static(keys(*pairs), classes="keys", id=id)


def row(key: str, label: str, detail: str = "", color: str = "$accent") -> str:
    """One menu row: a hotkey badge in the row's colour, the label, then an optional dim detail."""
    k = f"[b $background on {color}] {key} [/]" if key else "   "
    tail = f"  [dim]{detail}[/]" if detail else ""
    return f"{k}  {label}{tail}"


class KeyList(OptionList):
    """An OptionList that also moves with j/k, like every other list in a terminal."""
    BINDINGS = [("j", "cursor_down", "Down"), ("k", "cursor_up", "Up")]


__all__ = ["trail", "header", "keys", "key_line", "row", "KeyList", "Option"]
