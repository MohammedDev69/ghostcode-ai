"""Generate the polished app/tray icon set and the Windows .ico file."""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtWidgets import QApplication

from app.state_manager import AppState
from ui.icons import APP_SIZES, app_pixmap, state_pixmap

ASSETS = ROOT / "assets"
ICONS = ASSETS / "icons"

ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def png_bytes(pixmap) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not pixmap.save(buffer, "PNG"):
        raise RuntimeError("Could not encode PNG")
    return bytes(buffer.data())


def write_ico(path: Path) -> None:
    images = [png_bytes(app_pixmap(size)) for size in ICO_SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = []
    for size, data in zip(ICO_SIZES, images):
        width = 0 if size >= 256 else size
        entries.append(
            struct.pack("<BBBBHHII", width, width, 0, 0, 1, 32, len(data), offset)
        )
        offset += len(data)
    path.write_bytes(header + b"".join(entries) + b"".join(images))


def main() -> int:
    app = QApplication([])  # noqa: F841 - required before QPixmap
    ASSETS.mkdir(parents=True, exist_ok=True)
    ICONS.mkdir(parents=True, exist_ok=True)
    app_256 = app_pixmap(256)
    app_256.save(str(ASSETS / "ghostcode-icon.png"), "PNG")
    for state in AppState:
        state_pixmap(state, 64).save(str(ICONS / f"{state.value}.png"), "PNG")
    write_ico(ASSETS / "app.ico")
    print(f"Wrote {ASSETS / 'app.ico'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
