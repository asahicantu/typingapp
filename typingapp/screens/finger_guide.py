"""The finger guide drawing: a small keyboard of the practice language with the next key lit,
two hands with the finger to use lit up, and a one-line description below.

Built from Content pieces, not markup strings: key labels like "[" or "\\" would otherwise be
parsed as markup (textual.markup.escape doesn't cover a lone "[" or a trailing backslash)."""
from __future__ import annotations
from textual.content import Content

from typingapp.engine.keyboard_map import finger_for_char, key_position, layout_for

KEY_WIDTH = 3
ROW_OFFSETS = [0, 2, 3, 1]            # stagger of number/top/home/bottom rows (bottom starts with ⇧)
TARGET = "b $background on $accent"   # the key to press
HELPER = "b $background on $primary"  # Shift, held by the other hand
LIT_FINGER = "b $accent"
HELPER_FINGER = "b $primary"
SAME_FINGER = "$primary"              # other keys the same finger owns
OTHER = "dim"
KEY_NAMES = {" ": "SPACE", "\n": "ENTER", "\t": "TAB"}

# Finger heights in lines, drawn like a hand seen from above: middle tallest, pinky shortest.
_HEIGHTS = {"pinky": 2, "ring": 3, "middle": 4, "index": 3}
_HAND_ROWS = 4
_LEFT_ORDER = ["pinky", "ring", "middle", "index"]


def _shift_finger(char: str, language: str) -> tuple[str, str] | None:
    """The pinky that holds Shift — always on the other hand — or None if no Shift is needed."""
    finger = finger_for_char(char, language)
    pos = key_position(char, language)
    if not (finger and pos and pos[3]):
        return None
    return ("Right" if finger[0] == "Left" else "Left", "pinky")


def render_keyboard(char: str, language: str) -> list[Content]:
    layout = layout_for(language)
    pos = key_position(char, language)
    # only light a key if it's on *this* keyboard (key_position may have found it on another)
    target = (pos[1], pos[2]) if pos and layout_for(pos[0]) is layout else None
    finger = finger_for_char(char, language)
    shift = _shift_finger(char, language)

    def key(label: str, style: str, width: int = KEY_WIDTH) -> tuple[str, str]:
        return label.center(width), style

    lines = []
    for r, keys in enumerate(layout["rows"]):
        parts: list = [" " * ROW_OFFSETS[r]]
        if r == 3:
            parts.append(key("⇧", HELPER if shift and shift[0] == "Left" else OTHER))
        for c, k in enumerate(keys):
            if target == (r, c):
                style = TARGET
            elif finger is not None and finger_for_char(k, language) == finger:
                style = SAME_FINGER
            else:
                style = OTHER
            parts.append(key(k.upper(), style))
        if r == 2:
            parts.append(key("⏎", TARGET if char == "\n" else OTHER))
        if r == 3:
            parts.append(key("⇧", HELPER if shift and shift[0] == "Right" else OTHER))
        lines.append(Content.assemble(*parts))
    lines.append(Content.assemble(" " * (ROW_OFFSETS[3] + KEY_WIDTH * 3),
                                  key("space", TARGET if char == " " else OTHER, KEY_WIDTH * 6)))
    return lines


def render_hands(finger: tuple[str, str] | None, shift: tuple[str, str] | None = None) -> list[Content]:
    """Two hands, fingers up, the one to use lit. Thumbs sit low, beside the index fingers."""
    def style(hand: str, name: str) -> str:
        return LIT_FINGER if (hand, name) == finger else HELPER_FINGER if (hand, name) == shift else OTHER

    def fingers(hand: str, order: list[str], row: int) -> list:
        parts: list = []
        for name in order:
            top = _HAND_ROWS - _HEIGHTS[name]
            parts.append(("  ", "") if row < top else ("▄▄" if row == top else "██", style(hand, name)))
            parts.append(" ")
        return parts

    def thumb(hand: str, row: int) -> tuple[str, str]:
        return ("▄▄", style(hand, "thumb")) if row == _HAND_ROWS - 1 else ("  ", "")

    lines = []
    for row in range(_HAND_ROWS):
        lines.append(Content.assemble(
            *fingers("Left", _LEFT_ORDER, row), thumb("Left", row), "    ",
            thumb("Right", row), " ", *fingers("Right", _LEFT_ORDER[::-1], row),
        ))
    # the palm joins the four fingers, so the drawing reads as a hand rather than a bar chart
    palm = ("▀" * (len(_LEFT_ORDER) * 3 - 1), OTHER)
    lines.append(Content.assemble(palm, " " * 10, palm))  # 10 = left thumb + gap + right thumb + space
    lines.append(Content.assemble(("    left", OTHER), " " * 14, ("right", OTHER)))
    return lines


def describe(char: str, language: str) -> Content:
    finger = finger_for_char(char, language)
    label = KEY_NAMES.get(char, char.upper())
    layout_name = layout_for(language)["name"]
    if finger is None:
        return Content.styled(f"{label} has no key on the {layout_name} keyboard", OTHER)
    hand, name = finger
    parts: list = [(f"{hand.lower()} {name}", LIT_FINGER), " presses ", (label, "b")]
    shift = _shift_finger(char, language)
    if shift:
        parts += [("  ·  ", OTHER), "hold ", ("⇧ shift", HELPER_FINGER), f" with your {shift[0].lower()} pinky"]
    parts.append((f"  ·  {layout_name}", OTHER))
    return Content.assemble(*parts)


def render(char: str, language: str) -> Content:
    """The whole guide: keyboard and hands side by side, the description underneath."""
    kb = render_keyboard(char, language)
    hands = render_hands(finger_for_char(char, language), _shift_finger(char, language))
    width = max(line.cell_length for line in kb) + 4
    kb += [Content("")] * (len(hands) - len(kb))
    rows = [k.pad_right(width - k.cell_length) + h for k, h in zip(kb, hands)]
    return Content("\n").join([*rows, Content(""), describe(char, language)])
