"""Programmatically drawn tray and application icons.

Drawing icons at runtime keeps the build self-contained and makes each state
crisp at 16 px without shipping a pile of bitmaps.  The mark is a small ghost
with a state-coloured body.
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

from app.state_manager import AppState
from config.defaults import APP_VERSION

STATE_COLORS = {
    AppState.IDLE: "#22c55e",
    AppState.LISTENING: "#facc15",
    AppState.PROCESSING: "#3b82f6",
    AppState.COMPLETED: "#10b981",
    AppState.ERROR: "#ef4444",
}

TRAY_SIZES = (16, 20, 24, 32, 48, 64)
APP_SIZES = (16, 24, 32, 48, 64, 128, 256)


def _ghost_path(left: float, top: float, width: float, bottom: float, hump: float) -> QPainterPath:
    right = left + width
    path = QPainterPath(QPointF(left, bottom))
    path.lineTo(left, top + width / 2.0)
    path.arcTo(QRectF(left, top, width, width), 180.0, -180.0)
    path.lineTo(right, bottom)
    segment = width / 3.0
    for index in range(3):
        x1 = right - index * segment
        x2 = x1 - segment
        path.quadTo(QPointF((x1 + x2) / 2.0, bottom + hump), QPointF(x2, bottom))
    path.closeSubpath()
    return path


def _draw_ghost(painter: QPainter, size: int, color: str, *, compact: bool = False) -> None:
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    scale = float(size)
    width = scale * 0.68
    left = (scale - width) / 2.0
    top = scale * 0.11
    body_bottom = scale * 0.80
    hump = scale * 0.075

    base = QColor(color)
    gradient = QLinearGradient(0, top, 0, body_bottom)
    gradient.setColorAt(0.0, base.lighter(128))
    gradient.setColorAt(1.0, base)
    path = _ghost_path(left, top, width, body_bottom, hump)
    painter.setBrush(gradient)
    outline = QPen(base.darker(165), max(1.0, scale * 0.028))
    outline.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(outline)
    painter.drawPath(path)

    eye_color = QColor("#08101f")
    eye_w = max(1.5, width * 0.125)
    eye_h = max(1.8, width * 0.155)
    eye_y = top + width * 0.52
    for direction in (-1, 1):
        center_x = left + width / 2.0 + direction * width * 0.20
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(eye_color)
        painter.drawEllipse(
            QRectF(center_x - eye_w / 2.0, eye_y, eye_w, eye_h)
        )

    if compact:
        return
    if size >= 32:
        # Tiny specular highlight makes the mark feel less flat.
        highlight = QColor(255, 255, 255, 60)
        painter.setBrush(highlight)
        painter.drawEllipse(
            QRectF(left + width * 0.20, top + width * 0.22, width * 0.16, width * 0.16)
        )


def state_pixmap(state: AppState, size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        _draw_ghost(painter, size, STATE_COLORS.get(state, STATE_COLORS[AppState.IDLE]), compact=size < 24)
    finally:
        painter.end()
    return pixmap


@lru_cache(maxsize=8)
def state_icon(state: AppState) -> QIcon:
    icon = QIcon()
    for size in TRAY_SIZES:
        icon.addPixmap(state_pixmap(state, size))
    return icon


@lru_cache(maxsize=1)
def app_pixmap(size: int = 256) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        background = QLinearGradient(0, 0, 0, size)
        background.setColorAt(0.0, QColor("#1e1b4b"))
        background.setColorAt(1.0, QColor("#090d18"))
        painter.setBrush(background)
        painter.setPen(QPen(QColor("#4f46e5"), max(2.0, size * 0.02)))
        radius = size * 0.22
        painter.drawRoundedRect(
            QRectF(size * 0.02, size * 0.02, size * 0.96, size * 0.96), radius, radius
        )
        painter.save()
        scale = 0.70
        painter.translate(size * (1 - scale) / 2.0, size * (1 - scale) / 2.0 + size * 0.02)
        _draw_ghost(painter, int(size * scale), "#818cf8")
        painter.restore()
        if size >= 128:
            painter.setPen(QPen(QColor(196, 181, 253, 150), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                QRectF(size * 0.075, size * 0.075, size * 0.85, size * 0.85),
                radius * 0.72,
                radius * 0.72,
            )
    finally:
        painter.end()
    return pixmap


@lru_cache(maxsize=1)
def app_icon() -> QIcon:
    icon = QIcon()
    for size in APP_SIZES:
        icon.addPixmap(app_pixmap(size))
    return icon


def about_text(data_dir: str) -> str:
    return (
        f"<b>GhostCode AI {APP_VERSION}</b><br>"
        "A tray-first AI coding agent for Windows.<br><br>"
        "Capture is active only while the tray icon is yellow. "
        "Keystrokes are never stored, logged, or sent anywhere except the "
        "AI provider you configure.<br><br>"
        f"Settings and logs: <code>{data_dir}</code><br><br>"
        "Runs as a standard user (asInvoker). No telemetry. Generated code is "
        "never executed by GhostCode AI."
    )
