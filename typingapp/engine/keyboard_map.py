from __future__ import annotations

# Each language's QWERTY keyboard as four rows (number, top, home, bottom), unshifted and
# shifted, every row starting at the key under the left pinky (1 / Q / A / Z). Touch typing
# assigns fingers by column, so the finger for any key falls out of where it sits — one
# table drives both the finger lookup and the on-screen keyboard drawing.
LAYOUTS: dict[str, dict[str, list[str]]] = {
    "en": {  # US
        "name": "US QWERTY",
        "rows": ["1234567890-=", "qwertyuiop[]", "asdfghjkl;'", "zxcvbnm,./"],
        "shift": ["!@#$%^&*()_+", "QWERTYUIOP{}", 'ASDFGHJKL:"', "ZXCVBNM<>?"],
    },
    "es": {  # Spain
        "name": "Spanish QWERTY",
        "rows": ["1234567890'¡", "qwertyuiop`+", "asdfghjklñ´ç", "zxcvbnm,.-"],
        "shift": ['!"·$%&/()=?¿', "QWERTYUIOP^*", "ASDFGHJKLÑ¨Ç", "ZXCVBNM;:_"],
    },
    "fr": {  # Canadian French — the QWERTY keyboard French is typed on
        "name": "Canadian French QWERTY",
        "rows": ["1234567890-=", "qwertyuiop^¸", "asdfghjkl;`<", "zxcvbnm,.é"],
        "shift": ['!"/$%?&*()_+', "QWERTYUIOP^¨", "ASDFGHJKL:`>", "ZXCVBNM'.É"],
    },
    "no": {  # Norway
        "name": "Norwegian QWERTY",
        "rows": ["1234567890+\\", "qwertyuiopå¨", "asdfghjkløæ'", "zxcvbnm,.-"],
        "shift": ['!"#¤%&/()=?`', "QWERTYUIOPÅ^", "ASDFGHJKLØÆ*", "ZXCVBNM;:_"],
    },
}

# Finger per column, the same on every row; columns past the last entry are right-pinky reaches.
_COLUMN_FINGERS = [
    ("Left", "pinky"), ("Left", "ring"), ("Left", "middle"), ("Left", "index"), ("Left", "index"),
    ("Right", "index"), ("Right", "index"), ("Right", "middle"), ("Right", "ring"), ("Right", "pinky"),
]
_SPECIAL = {" ": ("Left", "thumb"), "\n": ("Right", "pinky")}


def layout_for(language: str) -> dict[str, list[str]]:
    return LAYOUTS.get(language, LAYOUTS["en"])


def key_position(char: str, language: str = "en") -> tuple[str, int, int, bool] | None:
    """Where `char` sits: (layout language, row, column, needs shift), or None.
    Looks in the practice language's keyboard first, then US, then the others."""
    if len(char) != 1:
        return None
    order = [language, "en", *LAYOUTS]
    for lang in dict.fromkeys(l for l in order if l in LAYOUTS):
        layout = LAYOUTS[lang]
        for shifted, rows in ((False, layout["rows"]), (True, layout["shift"])):
            for r, keys in enumerate(rows):
                c = keys.find(char)
                if c != -1:
                    return lang, r, c, shifted
    return None


def finger_for_char(char: str, language: str = "en") -> tuple[str, str] | None:
    """Return (hand, finger) for `char` on the practice language's QWERTY keyboard, or None
    if it has no key. Shifted characters map to the finger of their unshifted key."""
    if char in _SPECIAL:
        return _SPECIAL[char]
    pos = key_position(char, language)
    if pos is None:
        return None
    _, _, col, _ = pos
    return _COLUMN_FINGERS[min(col, len(_COLUMN_FINGERS) - 1)]
