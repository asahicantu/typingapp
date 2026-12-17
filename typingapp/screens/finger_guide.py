"""The finger guide drawing: a small keyboard of the practice language with the next key lit,
two hands with the finger to use lit up, and a one-line description below.

Built from Content pieces, not markup strings: key labels like "[" or "\\" would otherwise be
parsed as markup (textual.markup.escape doesn't cover a lone "[" or a trailing backslash)."""
from __future__ import annotations
from textual.content import Content

from typingapp.engine.keyboard_map import finger_for_char, key_position, layout_for

KEY_WIDTH = 3
GAP = " "                             # keys are separate squares, a column of background between
TARGET = "b $background on $accent"   # the key to press
HELPER = "b $background on $primary"  # Shift, held by the other hand
LIT_FINGER = "b $accent"
HELPER_FINGER = "b $primary"
OTHER = "dim"
KEY_NAMES = {" ": "SPACE", "\n": "ENTER", "\t": "TAB"}
# One colour per finger, used on its keys and on the hands, so the eye links the two.
ZONE = {"pinky": "$secondary", "ring": "$primary", "middle": "$success", "index": "$finger-index",
        "thumb": "$text-muted"}

# Finger lengths in lines, drawn like a hand seen from above: middle tallest, pinky shortest.
_HEIGHTS = {"pinky": 1, "ring": 2, "middle": 3, "index": 2}
_HAND_ROWS = 4                        # fingertip row + the longest finger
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

    def key(label: str, owner: tuple[str, str] | None, lit: str | None = None, width: int = KEY_WIDTH):
        if lit:
            style = lit
        elif owner is None:
            style = "$text-muted on $panel"
        elif owner == finger:
            style = f"b $text on {ZONE[owner[1]]} 40%"   # the other keys this finger owns
        else:
            style = f"{ZONE[owner[1]]} on $panel"
        return [(label.center(width), style), GAP]

    def shift_key(side: str, width: int):
        return key("⇧", (side, "pinky"), HELPER if shift and shift[0] == side else None, width)

    lines = []
    for r, keys in enumerate(layout["rows"]):
        parts: list = []
        parts += {1: key("tab", None, width=4), 2: key("caps", None, width=5),
                  3: shift_key("Left", 6)}.get(r, [])
        for c, k in enumerate(keys):
            parts += key(k.upper(), finger_for_char(k, language), TARGET if target == (r, c) else None)
        parts += {0: key("⌫", None, width=5), 2: key("⏎", ("Right", "pinky"), TARGET if char == "\n" else None, 5),
                  3: shift_key("Right", 6)}.get(r, [])
        lines.append(Content.assemble(*parts))
    lines.append(Content.assemble(" " * 15, *key("space", ("Left", "thumb"), TARGET if char == " " else None, 23)))
    return lines


def render_hands(finger: tuple[str, str] | None, shift: tuple[str, str] | None = None) -> list[Content]:
    """Two outlined hands seen from above, fingers up; the finger to use is filled in."""
    def look(hand: str, name: str) -> tuple[str, bool]:
        if (hand, name) == finger:
            return LIT_FINGER, True
        if (hand, name) == shift:
            return HELPER_FINGER, True
        return ZONE[name], False

    def finger_cell(hand: str, name: str, row: int) -> tuple[str, str]:
        style, filled = look(hand, name)
        top = _HAND_ROWS - 1 - _HEIGHTS[name]
        if row < top:
            return "  ", ""
        return ("╭╮" if row == top else "██" if filled else "││"), style

    def thumb(hand: str, row: int) -> tuple[str, str]:
        style, filled = look(hand, "thumb")
        return ("╭╮" if row == 0 else "██" if filled else "╰╯"), style

    palm_w = len(_LEFT_ORDER) * 3 - 1
    lines = []
    for row in range(_HAND_ROWS):
        left = [p for n in _LEFT_ORDER for p in (finger_cell("Left", n, row), " ")]
        right = [p for n in _LEFT_ORDER[::-1] for p in (finger_cell("Right", n, row), " ")]
        lines.append(Content.assemble(*left, " " * 6, *right))
    for row in range(2):   # the palm, with the thumb tucked against its inner side
        edge = ("│" + " " * (palm_w - 2) + "│") if row == 0 else ("╰" + "─" * (palm_w - 2) + "╯")
        lines.append(Content.assemble(
            (edge, "$text-muted"), thumb("Left", row), "  ", thumb("Right", row), (edge, "$text-muted")))
    lines.append(Content.assemble(("left".center(palm_w), OTHER), " " * 7, ("right".center(palm_w), OTHER)))
    return lines


def legend() -> Content:
    return Content.assemble(*[p for n in _LEFT_ORDER for p in (("■ ", ZONE[n]), (f"{n}  ", OTHER))])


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
    return Content("\n").join([*rows, Content(""), describe(char, language), legend()])
