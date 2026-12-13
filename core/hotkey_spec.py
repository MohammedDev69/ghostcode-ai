"""Parsing and formatting of global hotkey descriptions.

Pure Python (no Qt, no Win32 calls) so configuration can validate hotkeys in
isolation and tests do not need a GUI or a desktop.
"""

from __future__ import annotations

from dataclasses import dataclass

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000


class HotkeyFormatError(ValueError):
    """The user supplied a hotkey string that cannot be registered."""


@dataclass(frozen=True, slots=True)
class HotkeySpec:
    modifiers: int
    vk: int
    key_name: str

    @property
    def registration_modifiers(self) -> int:
        return self.modifiers | MOD_NOREPEAT

    def __str__(self) -> str:  # pragma: no cover - convenience
        return format_hotkey(self)


_MODIFIER_ALIASES = {
    "CTRL": MOD_CONTROL,
    "CONTROL": MOD_CONTROL,
    "ALT": MOD_ALT,
    "SHIFT": MOD_SHIFT,
    "WIN": MOD_WIN,
    "WINDOWS": MOD_WIN,
    "META": MOD_WIN,
}

# Canonical order mirrors the way Windows tools display shortcuts.
_MODIFIER_ORDER = (
    ("CTRL", MOD_CONTROL),
    ("ALT", MOD_ALT),
    ("SHIFT", MOD_SHIFT),
    ("WIN", MOD_WIN),
)

_NAMED_KEYS = {
    "SPACE": (0x20, "SPACE"),
    "ENTER": (0x0D, "ENTER"),
    "RETURN": (0x0D, "ENTER"),
    "TAB": (0x09, "TAB"),
    "ESC": (0x1B, "ESC"),
    "ESCAPE": (0x1B, "ESC"),
    "BACKSPACE": (0x08, "BACKSPACE"),
    "INSERT": (0x2D, "INSERT"),
    "DELETE": (0x2E, "DELETE"),
    "DEL": (0x2E, "DELETE"),
    "HOME": (0x24, "HOME"),
    "END": (0x23, "END"),
    "PAGEUP": (0x21, "PAGEUP"),
    "PGUP": (0x21, "PAGEUP"),
    "PAGEDOWN": (0x22, "PAGEDOWN"),
    "PGDN": (0x22, "PAGEDOWN"),
    "LEFT": (0x25, "LEFT"),
    "UP": (0x26, "UP"),
    "RIGHT": (0x27, "RIGHT"),
    "DOWN": (0x28, "DOWN"),
    "PLUS": (0xBB, "PLUS"),
    "MINUS": (0xBD, "MINUS"),
    "SEMICOLON": (0xBA, "SEMICOLON"),
    "EQUALS": (0xBB, "EQUALS"),
    "COMMA": (0xBC, "COMMA"),
    "PERIOD": (0xBE, "PERIOD"),
    "DOT": (0xBE, "PERIOD"),
    "SLASH": (0xBF, "SLASH"),
    "BACKTICK": (0xC0, "BACKTICK"),
    "GRAVE": (0xC0, "BACKTICK"),
    "LBRACKET": (0xDB, "LBRACKET"),
    "BACKSLASH": (0xDC, "BACKSLASH"),
    "RBRACKET": (0xDD, "RBRACKET"),
    "QUOTE": (0xDE, "QUOTE"),
}

_SYMBOL_KEYS = {
    "+": (0xBB, "PLUS"),
    "-": (0xBD, "MINUS"),
    "=": (0xBB, "EQUALS"),
    ",": (0xBC, "COMMA"),
    ".": (0xBE, "PERIOD"),
    "/": (0xBF, "SLASH"),
    "`": (0xC0, "BACKTICK"),
    "[": (0xDB, "LBRACKET"),
    "\\": (0xDC, "BACKSLASH"),
    "]": (0xDD, "RBRACKET"),
    "'": (0xDE, "QUOTE"),
}

for _n in range(1, 25):
    _NAMED_KEYS[f"F{_n}"] = (0x6F + _n, f"F{_n}")

for _char in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    _NAMED_KEYS[_char] = (ord(_char), _char)


def _lookup_key(token: str) -> tuple[int, str] | None:
    upper = token.upper()
    if upper in _NAMED_KEYS:
        return _NAMED_KEYS[upper]
    if token in _SYMBOL_KEYS:
        return _SYMBOL_KEYS[token]
    return None


def parse_hotkey(spec: str) -> HotkeySpec:
    """Parse ``CTRL+SHIFT+G`` (or user variants) into a :class:`HotkeySpec`."""
    if not isinstance(spec, str):
        raise HotkeyFormatError("Hotkey must be text")
    tokens = [part.strip() for part in spec.split("+")]
    if any(not part for part in tokens) and spec.strip().upper() not in ("PLUS",):
        # "CTRL++" is ambiguous; tell the user the supported name.
        raise HotkeyFormatError("Hotkey contains an empty key. Use PLUS for the + key.")
    modifiers = 0
    keys: list[tuple[int, str]] = []
    for token in tokens:
        upper = token.upper()
        if upper in _MODIFIER_ALIASES:
            bit = _MODIFIER_ALIASES[upper]
            if modifiers & bit:
                raise HotkeyFormatError(f"Modifier repeated: {token}")
            modifiers |= bit
            continue
        looked_up = _lookup_key(token)
        if looked_up is None:
            raise HotkeyFormatError(f"Unsupported key: {token}")
        keys.append(looked_up)

    if len(keys) != 1:
        raise HotkeyFormatError("Use exactly one non-modifier key, for example CTRL+SHIFT+G")
    if modifiers == 0:
        raise HotkeyFormatError("Hotkey needs at least one modifier (CTRL, ALT, SHIFT or WIN)")
    vk, key_name = keys[0]
    return HotkeySpec(modifiers=modifiers, vk=vk, key_name=key_name)


def format_hotkey(spec: HotkeySpec) -> str:
    parts = [name for name, bit in _MODIFIER_ORDER if spec.modifiers & bit]
    parts.append(spec.key_name)
    return "+".join(parts)


def normalize_hotkey(spec: str) -> str:
    return format_hotkey(parse_hotkey(spec))


def hotkeys_equal_ignoring_case(left: str, right: str) -> bool:
    try:
        return parse_hotkey(left) == parse_hotkey(right)
    except HotkeyFormatError:
        return False
