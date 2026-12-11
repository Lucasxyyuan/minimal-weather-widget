# -*- coding: utf-8 -*-
"""
Apple Weather 极简风格高清矢量图标模块
配色克制遵循 Apple HIG：纯白立体云朵、柔和暖金太阳 (#FFD60A)、清透冰蓝雨雪 (#64D2FF)
"""

from __future__ import annotations

import math
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)

APPLE_SUN = QColor("#FFD60A")
APPLE_CYAN = QColor("#64D2FF")


def _draw_cloud(painter: QPainter, cx: float, cy: float, scale: float, alpha_top: int = 248, alpha_bot: int = 195) -> None:
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    w = 34.0 * scale
    h = 13.0 * scale
    base_rect = QRectF(cx - w * 0.48, cy - h * 0.15, w * 0.96, h)
    path.addRoundedRect(base_rect, h * 0.5, h * 0.5)
    path.addEllipse(QPointF(cx - w * 0.18, cy - h * 0.25), 8.5 * scale, 8.5 * scale)
    path.addEllipse(QPointF(cx + w * 0.12, cy - h * 0.42), 10.5 * scale, 10.5 * scale)
    path.addEllipse(QPointF(cx + w * 0.30, cy - h * 0.05), 6.5 * scale, 6.5 * scale)
    path = path.simplified()

    grad = QLinearGradient(cx, cy - 14 * scale, cx, cy + 12 * scale)
    grad.setColorAt(0.0, QColor(255, 255, 255, alpha_top))
    grad.setColorAt(1.0, QColor(215, 222, 232, alpha_bot))

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(grad))
    painter.drawPath(path)


def _draw_sun_core(painter: QPainter, cx: float, cy: float, r: float) -> None:
    grad = QRadialGradient(cx - r * 0.2, cy - r * 0.2, r * 1.35)
    grad.setColorAt(0.0, QColor("#FFF3B0"))
    grad.setColorAt(0.6, APPLE_SUN)
    grad.setColorAt(1.0, QColor("#FF9F0A"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(grad))
    painter.drawEllipse(QPointF(cx, cy), r, r)


def _draw_moon(painter: QPainter, cx: float, cy: float, r: float) -> None:
    outer = QPainterPath()
    outer.addEllipse(QPointF(cx, cy), r, r)
    cut = QPainterPath()
    cut.addEllipse(QPointF(cx + r * 0.42, cy - r * 0.28), r * 0.88, r * 0.88)
    crescent = outer.subtracted(cut)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(242, 242, 247, 235))
    painter.drawPath(crescent)


def draw_weather_icon(painter: QPainter, rect: QRectF, kind: str, is_day: bool = True) -> None:
    """Apple Weather 极简风格天气图标"""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    cx = rect.center().x()
    cy = rect.center().y()
    s = min(rect.width(), rect.height()) / 48.0

    if kind == "sun":
        if is_day:
            _draw_sun_core(painter, cx, cy, 12.0 * s)
        else:
            _draw_moon(painter, cx, cy, 11.5 * s)

    elif kind == "partly_cloudy":
        if is_day:
            _draw_sun_core(painter, cx - 6.5 * s, cy - 5.5 * s, 8.8 * s)
        else:
            _draw_moon(painter, cx - 6.5 * s, cy - 5.5 * s, 8.5 * s)
        _draw_cloud(painter, cx + 3.0 * s, cy + 4.5 * s, 0.94 * s, 250, 205)

    elif kind == "cloudy":
        _draw_cloud(painter, cx - 4.0 * s, cy - 3.0 * s, 0.80 * s, 150, 115)
        _draw_cloud(painter, cx + 2.5 * s, cy + 3.5 * s, 0.95 * s, 248, 200)

    elif kind == "fog":
        _draw_cloud(painter, cx, cy - 3.0 * s, 0.88 * s, 225, 175)
        pen = QPen(QColor(255, 255, 255, 135), max(1.4, 2.0 * s), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        for idx, offset_y in enumerate((8.5, 13.0)):
            half_w = (11.5 - idx * 2.5) * s
            painter.drawLine(QPointF(cx - half_w, cy + offset_y * s), QPointF(cx + half_w, cy + offset_y * s))

    elif kind in ("drizzle", "rain", "heavy_rain"):
        _draw_cloud(painter, cx, cy - 3.5 * s, 0.95 * s, 242, 188)
        pen = QPen(APPLE_CYAN, max(1.6, 2.2 * s), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        xs = [-5.5, 3.5] if kind == "drizzle" else ([-8.5, 0.0, 8.5] if kind == "rain" else [-10.5, -3.5, 3.5, 10.5])
        drop_len = 5.5 if kind == "drizzle" else (7.2 if kind == "rain" else 9.0)
        for idx, dx in enumerate(xs):
            y0 = cy + (7.8 + (idx % 2) * 1.5) * s
            x0 = cx + dx * s
            painter.drawLine(QPointF(x0, y0), QPointF(x0 - 2.3 * s, y0 + drop_len * s))

    elif kind == "snow":
        _draw_cloud(painter, cx, cy - 4.0 * s, 0.94 * s, 248, 200)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(225, 245, 255, 240))
        for dx, dy in ((-8.0, 10.5), (0.0, 13.5), (8.0, 10.5), (-4.0, 16.0), (4.5, 16.0)):
            painter.drawEllipse(QPointF(cx + dx * s, cy + dy * s), 1.8 * s, 1.8 * s)

    elif kind == "thunder":
        _draw_cloud(painter, cx, cy - 4.0 * s, 0.95 * s, 225, 165)
        bolt = QPainterPath()
        bolt.moveTo(cx + 1.5 * s, cy + 4.5 * s)
        bolt.lineTo(cx - 4.0 * s, cy + 12.0 * s)
        bolt.lineTo(cx + 0.5 * s, cy + 12.0 * s)
        bolt.lineTo(cx - 2.0 * s, cy + 19.5 * s)
        bolt.lineTo(cx + 5.5 * s, cy + 10.5 * s)
        bolt.lineTo(cx + 1.0 * s, cy + 10.5 * s)
        bolt.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(APPLE_SUN)
        painter.drawPath(bolt)
    else:
        _draw_cloud(painter, cx, cy + 2.0 * s, 0.95 * s, 248, 200)

    painter.restore()


def draw_minimal_umbrella(painter: QPainter, rect: QRectF, active: bool) -> None:
    """绘制清晰高辨识度 Apple SF Symbols 风格波浪边雨伞图标（无需带伞与需带伞均清晰可见）"""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    cx = rect.center().x()
    cy = rect.center().y() + 0.5
    s = min(rect.width(), rect.height()) / 24.0
    col = APPLE_CYAN if active else QColor(255, 255, 255, 215)

    # 需带伞时在伞顶上方点缀两颗精致冰蓝雨滴
    if active:
        drop_pen = QPen(APPLE_CYAN, max(1.2, 1.4 * s), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(drop_pen)
        painter.drawLine(QPointF(cx - 5.8 * s, cy - 9.8 * s), QPointF(cx - 6.8 * s, cy - 7.4 * s))
        painter.drawLine(QPointF(cx + 6.2 * s, cy - 9.8 * s), QPointF(cx + 5.2 * s, cy - 7.4 * s))

    # 顶部伞尖 + 底部 J 形弯柄
    pen = QPen(col, max(1.35, 1.65 * s), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.drawLine(QPointF(cx, cy - 8.6 * s), QPointF(cx, cy - 6.5 * s))
    painter.drawLine(QPointF(cx, cy + 0.8 * s), QPointF(cx, cy + 6.8 * s))
    hook = QPainterPath()
    hook.moveTo(cx, cy + 6.8 * s)
    hook.arcTo(QRectF(cx - 3.8 * s, cy + 4.9 * s, 3.8 * s, 3.8 * s), 0, -180)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(hook)

    # 经典三段波浪拱边伞面（一眼即可识别为雨伞）
    w_umb = 18.0 * s
    left_x = cx - w_umb * 0.5
    canopy = QPainterPath()
    canopy.setFillRule(Qt.FillRule.WindingFill)
    canopy.moveTo(left_x, cy + 1.2 * s)
    canopy.arcTo(QRectF(left_x, cy - 7.0 * s, w_umb, 16.4 * s), 180, -180)
    seg = w_umb / 3.0
    for i in range(3):
        nx = left_x + w_umb - (i + 1) * seg
        canopy.quadTo(nx + seg * 0.5, cy - 0.8 * s, nx, cy + 1.2 * s)
    canopy.closeSubpath()

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(col)
    painter.drawPath(canopy)

    painter.restore()


def create_tray_icon(need_umbrella: bool = False, status: str = "no_rain", temp_c: float | None = None) -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    p.setPen(QPen(QColor(255, 255, 255, 45), 1.5))
    p.setBrush(QColor(28, 28, 30, 235))
    p.drawRoundedRect(QRectF(2, 2, 60, 60), 14, 14)

    if need_umbrella:
        draw_minimal_umbrella(p, QRectF(10, 6, 44, 38), True)
    else:
        draw_weather_icon(p, QRectF(10, 5, 44, 38), "partly_cloudy", True)

    if temp_c is not None:
        p.setPen(QColor("#FFFFFF"))
        p.setFont(QFont("Microsoft YaHei", 10, QFont.Weight.DemiBold))
        p.drawText(QRectF(2, 41, 60, 20), Qt.AlignmentFlag.AlignCenter, f"{round(temp_c)}°")

    p.end()
    return QIcon(pix)
