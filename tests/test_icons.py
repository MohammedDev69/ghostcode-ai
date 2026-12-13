from __future__ import annotations

import struct
from pathlib import Path

import pytest

from app.state_manager import AppState
from ui.icons import APP_SIZES, app_icon, app_pixmap, state_icon, state_pixmap

ROOT = Path(__file__).resolve().parents[1]


def test_state_pixmaps_are_painted(qapp):
    colors = {}
    for state in AppState:
        pixmap = state_pixmap(state, 32)
        assert not pixmap.isNull()
        image = pixmap.toImage()
        color = image.pixelColor(16, 16)
        assert color.alpha() > 0
        colors[state] = color.name()
    assert colors[AppState.LISTENING] != colors[AppState.PROCESSING]
    assert colors[AppState.PROCESSING] != colors[AppState.ERROR]
    assert colors[AppState.IDLE] != colors[AppState.ERROR]


def test_state_icons_have_all_sizes(qapp):
    icon = state_icon(AppState.LISTENING)
    assert not icon.isNull()
    sizes = {size.width() for size in icon.availableSizes()}
    assert {16, 32, 48}.issubset(sizes)


def test_app_icon_renders(qapp):
    icon = app_icon()
    assert not icon.isNull()
    pixmap = app_pixmap(64)
    assert pixmap.toImage().pixelColor(32, 32).alpha() > 0
    assert max(APP_SIZES) == 256


def test_ico_file_is_valid():
    path = ROOT / "assets" / "app.ico"
    if not path.exists():
        pytest.skip("Run build/make_icons.py first")
    data = path.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert reserved == 0
    assert kind == 1
    assert count >= 5
    width, height, _colors, _res, _planes, _bits, size, offset = struct.unpack_from(
        "<BBBBHHII", data, 6
    )
    assert width in (0, 16)
    assert size > 0
    assert offset >= 6 + 16 * count
    assert data[offset : offset + 8] == b"\x89PNG\r\n\x1a\n"
