# -*- coding: utf-8 -*-
"""
全卡片沉浸式动态天气场景引擎 (纯 QPainter 矢量/粒子物理渲染，零图片资源依赖、极低内存开销)

支持全部天气动态场景：
- sun (晴朗白天)     : 右上角半轮暖阳 + 呼吸感丁达尔斜射光束照亮全组件 + 悬浮微尘光斑
- sun_night (晴朗夜晚): 右上角清辉弯月光晕 + 闪烁星空 + 偶发流星
- partly_cloudy (多云): 右上角柔和日/月光晕 + 慢速横向漂浮半透明立体云层
- cloudy (阴天)      : 多层深浅交错的柔和层云在组件上方与中部缓缓流淌
- fog (雾/浓雾)      : 丝绸般多层横向流动的柔雾波浪带
- drizzle/rain/heavy_rain (雨天): 全组件斜风细雨/大雨倾盆，落至组件最底部地面时触发真实水花飞溅与透视椭圆涟漪扩散
- thunder (雷阵雨)   : 倾盆大雨 + 底部水花涟漪 + 顶部暗云 + 随机天际闪电脉冲与分叉雷电
- snow (雪天)        : 漫天多景深雪花随微风摇曳飘落，接近组件底部时柔和消融淡出消失
"""

from __future__ import annotations

import math
import random
from typing import List, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)


class _RainDrop:
    __slots__ = ("x", "y", "vx", "vy", "length", "alpha", "thickness", "fg")

    def __init__(self, x: float, y: float, vx: float, vy: float, length: float, alpha: int, thickness: float, fg: bool):
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.length = length
        self.alpha = alpha
        self.thickness = thickness
        self.fg = fg


class _Ripple:
    __slots__ = ("x", "y", "rx", "max_rx", "alpha")

    def __init__(self, x: float, y: float, max_rx: float, alpha: float):
        self.x = x
        self.y = y
        self.rx = 1.2
        self.max_rx = max_rx
        self.alpha = alpha


class _SplashBead:
    __slots__ = ("x", "y", "vx", "vy", "alpha", "r")

    def __init__(self, x: float, y: float, vx: float, vy: float, alpha: float, r: float):
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.alpha = alpha
        self.r = r


class _SnowFlake:
    __slots__ = ("x", "y", "vy", "r", "phase", "freq", "sway_amp", "alpha", "crystalline", "fg")

    def __init__(
        self,
        x: float,
        y: float,
        vy: float,
        r: float,
        phase: float,
        freq: float,
        sway_amp: float,
        alpha: int,
        crystalline: bool,
        fg: bool,
    ):
        self.x = x
        self.y = y
        self.vy = vy
        self.r = r
        self.phase = phase
        self.freq = freq
        self.sway_amp = sway_amp
        self.alpha = alpha
        self.crystalline = crystalline
        self.fg = fg


class _CloudPuff:
    __slots__ = ("x", "y", "w", "h", "speed", "alpha")

    def __init__(self, x: float, y: float, w: float, h: float, speed: float, alpha: int):
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.speed = speed
        self.alpha = alpha


class WeatherSceneFX:
    """管理与渲染全卡片动态天气粒子与环境光效"""

    SCENE_PRESETS = [
        ("auto", "自动跟随实时天气"),
        ("sun_day", "晴朗日光（右上半轮暖阳）"),
        ("rain", "中雨淅沥（全屏降雨 + 落地水花）"),
        ("heavy_rain", "大雨倾盆（密集雨幕 + 飞溅涟漪）"),
        ("snow", "漫天飘雪（摇曳飘落 + 触底消融）"),
        ("thunder", "雷暴闪电（电闪雷鸣 + 暴雨溅地）"),
        ("partly_cloudy", "晴间多云（柔阳 + 浮云漫游）"),
        ("cloudy", "阴天层云（多层流云）"),
        ("fog", "轻雾弥漫（流动雾带）"),
        ("sun_night", "晴朗星夜（右上弯月 + 呼吸星光）"),
    ]

    def __init__(self, width: int = 408, height: int = 554):
        self.w = float(width)
        self.h = float(height)
        self.t = 0.0
        self.kind = "cloudy"
        self.is_day = True

        self.raindrops: List[_RainDrop] = []
        self.ripples: List[_Ripple] = []
        self.beads: List[_SplashBead] = []
        self.snowflakes: List[_SnowFlake] = []
        self.clouds: List[_CloudPuff] = []
        self.stars: List[Tuple[float, float, float, float]] = []      # (x_norm, y_norm, r, phase)
        self.sun_motes: List[Tuple[float, float, float, float]] = []  # (x_norm, y_norm, r, phase)

        # 雷电状态
        self.flash_alpha = 0.0
        self.bolt_segments: List[Tuple[QPointF, QPointF, float]] = []
        self.next_bolt_countdown = 2.8

        self._init_static_decor()
        self.set_scene("cloudy", True, force_reset=True)

    def _init_static_decor(self) -> None:
        rng = random.Random(42)
        self.stars = [
            (rng.uniform(0.06, 0.88), rng.uniform(0.04, 0.48), rng.uniform(0.8, 1.8), rng.uniform(0, 6.28))
            for _ in range(24)
        ]
        self.sun_motes = [
            (rng.uniform(0.22, 0.94), rng.uniform(0.05, 0.62), rng.uniform(1.3, 3.0), rng.uniform(0, 6.28))
            for _ in range(10)
        ]

    def resize(self, width: int, height: int) -> None:
        self.w = float(width)
        self.h = float(height)

    def set_scene(self, kind: str, is_day: bool = True, force_reset: bool = False) -> None:
        norm_kind = kind or "cloudy"
        if not force_reset and norm_kind == self.kind and bool(is_day) == self.is_day:
            return
        self.kind = norm_kind
        self.is_day = bool(is_day)

        self.raindrops.clear()
        self.ripples.clear()
        self.beads.clear()
        self.snowflakes.clear()
        self.clouds.clear()
        self.flash_alpha = 0.0
        self.bolt_segments.clear()

        if norm_kind in ("drizzle", "rain", "heavy_rain", "thunder"):
            self._seed_rain(norm_kind)
        if norm_kind == "snow":
            self._seed_snow()
        if norm_kind in ("partly_cloudy", "cloudy", "thunder"):
            self._seed_clouds(norm_kind)

    def _rain_params(self, kind: str) -> Tuple[int, float, Tuple[float, float], Tuple[float, float], Tuple[int, int]]:
        if kind == "drizzle":
            return (30, -0.8, (6.8, 9.5), (9.0, 14.0), (48, 95))
        if kind == "rain":
            return (58, -1.7, (10.8, 15.2), (14.0, 23.0), (65, 138))
        # heavy_rain / thunder
        return (88, -2.7, (14.5, 20.5), (18.0, 30.0), (78, 165))

    def _seed_rain(self, kind: str) -> None:
        count, vx_base, vy_rng, len_rng, a_rng = self._rain_params(kind)
        for i in range(count):
            vy = random.uniform(*vy_rng)
            vx = vx_base * (vy / vy_rng[1])
            fg = (i % 4 == 0)
            self.raindrops.append(
                _RainDrop(
                    x=random.uniform(-20.0, self.w + 60.0),
                    y=random.uniform(-self.h * 0.5, self.h),
                    vx=vx,
                    vy=vy,
                    length=random.uniform(*len_rng),
                    alpha=random.randint(*a_rng) if not fg else random.randint(45, 92),
                    thickness=random.uniform(1.0, 1.75 if kind in ("heavy_rain", "thunder") else 1.45),
                    fg=fg,
                )
            )

    def _seed_snow(self) -> None:
        for i in range(50):
            depth = random.random()
            r = 1.4 + depth * 3.3
            vy = 0.65 + depth * 1.25
            fg = (i % 3 == 0)
            self.snowflakes.append(
                _SnowFlake(
                    x=random.uniform(6.0, self.w - 6.0),
                    y=random.uniform(-self.h * 0.3, self.h),
                    vy=vy,
                    r=r,
                    phase=random.uniform(0.0, math.tau),
                    freq=random.uniform(0.8, 1.7),
                    sway_amp=random.uniform(0.25, 0.75),
                    alpha=int(95 + depth * 125) if not fg else int(75 + depth * 85),
                    crystalline=(r >= 3.5),
                    fg=fg,
                )
            )

    def _seed_clouds(self, kind: str) -> None:
        n = 3 if kind == "partly_cloudy" else 5
        for i in range(n):
            cw = random.uniform(150.0, 240.0)
            ch = random.uniform(44.0, 76.0)
            cy = random.uniform(16.0, 145.0 if kind == "partly_cloudy" else 235.0)
            cx = (self.w / n) * i + random.uniform(-30.0, 30.0)
            spd = random.uniform(0.16, 0.38)
            al = random.randint(18, 34) if kind != "thunder" else random.randint(24, 42)
            self.clouds.append(_CloudPuff(cx, cy, cw, ch, spd, al))

    def _ground_y_at(self, x: float) -> float:
        """贴合底部 20px 圆角弧度的真实落点高度，使边缘雨滴也自然落在圆角底边内"""
        r_corner = 20.0
        margin_b = 5.0
        base_y = self.h - margin_b
        if x < r_corner:
            dx = r_corner - x
            lift = r_corner - math.sqrt(max(0.0, r_corner * r_corner - dx * dx))
            return base_y - lift
        if x > self.w - r_corner:
            dx = x - (self.w - r_corner)
            lift = r_corner - math.sqrt(max(0.0, r_corner * r_corner - dx * dx))
            return base_y - lift
        return base_y

    def _spawn_lightning(self) -> None:
        self.flash_alpha = 115.0
        self.bolt_segments.clear()
        x0 = random.uniform(self.w * 0.28, self.w * 0.82)
        y0 = 4.0
        cur = QPointF(x0, y0)
        steps = random.randint(6, 9)
        for s in range(steps):
            nx = cur.x() + random.uniform(-22.0, 22.0)
            ny = cur.y() + random.uniform(16.0, 28.0)
            nxt = QPointF(nx, ny)
            w_seg = max(1.0, 2.5 - s * 0.22)
            self.bolt_segments.append((cur, nxt, w_seg))
            # 分叉支流
            if s in (2, 4) and random.random() < 0.75:
                bx = nx + random.uniform(-26.0, 26.0)
                by = ny + random.uniform(14.0, 26.0)
                self.bolt_segments.append((nxt, QPointF(bx, by), 1.0))
            cur = nxt

    def step(self, dt: float = 0.033) -> None:
        """推进一帧物理状态 (~30 FPS)"""
        self.t += dt

        # 1. 云朵缓慢漂移
        for c in self.clouds:
            c.x += c.speed
            if c.x - c.w * 0.6 > self.w:
                c.x = -c.w * 0.6

        # 2. 雨滴下落与触底溅射/涟漪
        if self.raindrops:
            max_ripples = 26
            max_beads = 38
            is_heavy = self.kind in ("heavy_rain", "thunder")
            for d in self.raindrops:
                d.x += d.vx
                d.y += d.vy
                gy = self._ground_y_at(max(6.0, min(self.w - 6.0, d.x)))
                if d.y >= gy:
                    hit_x = d.x
                    if 8.0 <= hit_x <= self.w - 8.0:
                        if len(self.ripples) < max_ripples and random.random() < (0.78 if is_heavy else 0.62):
                            self.ripples.append(
                                _Ripple(
                                    x=hit_x,
                                    y=gy - random.uniform(0.0, 2.2),
                                    max_rx=random.uniform(7.5, 13.5 if is_heavy else 10.5),
                                    alpha=random.uniform(135.0, 195.0),
                                )
                            )
                        if len(self.beads) < max_beads and random.random() < (0.75 if is_heavy else 0.50):
                            n_b = 2 if not is_heavy else random.randint(2, 3)
                            for _ in range(n_b):
                                self.beads.append(
                                    _SplashBead(
                                        x=hit_x,
                                        y=gy - 1.0,
                                        vx=random.uniform(-1.65, 1.65),
                                        vy=random.uniform(-3.1, -1.45),
                                        alpha=random.uniform(150.0, 220.0),
                                        r=random.uniform(0.9, 1.55),
                                    )
                                )
                    # 重新回到组件顶部随机位置循环下落
                    d.x = random.uniform(-10.0, self.w + 75.0)
                    d.y = random.uniform(-45.0, -5.0)

            # 更新底部椭圆涟漪扩散
            alive_ripples: List[_Ripple] = []
            for rp in self.ripples:
                rp.rx += 0.52
                rp.alpha *= 0.88
                if rp.rx < rp.max_rx and rp.alpha > 8.0:
                    alive_ripples.append(rp)
            self.ripples = alive_ripples

            # 更新飞溅小水珠抛物线回落
            alive_beads: List[_SplashBead] = []
            for bd in self.beads:
                bd.x += bd.vx
                bd.y += bd.vy
                bd.vy += 0.30  # 重力加速度
                bd.alpha *= 0.89
                gy = self._ground_y_at(max(6.0, min(self.w - 6.0, bd.x)))
                if bd.y <= gy + 1.0 and bd.alpha > 12.0:
                    alive_beads.append(bd)
            self.beads = alive_beads

        # 3. 雷暴闪电衰减与触发
        if self.kind == "thunder":
            if self.flash_alpha > 0.5:
                self.flash_alpha *= 0.80
            else:
                self.flash_alpha = 0.0
                self.bolt_segments.clear()
            self.next_bolt_countdown -= dt
            if self.next_bolt_countdown <= 0.0:
                self._spawn_lightning()
                self.next_bolt_countdown = random.uniform(4.2, 8.0)

        # 4. 雪花摇曳飘落与触底消融重置
        if self.snowflakes:
            breeze = math.sin(self.t * 0.35) * 0.25
            for sf in self.snowflakes:
                sf.y += sf.vy
                sf.x += breeze + math.sin(self.t * sf.freq + sf.phase) * sf.sway_amp
                if sf.x < -8.0:
                    sf.x = self.w + 6.0
                elif sf.x > self.w + 8.0:
                    sf.x = -6.0
                if sf.y >= self.h - 3.0:
                    sf.y = random.uniform(-28.0, -4.0)
                    sf.x = random.uniform(6.0, self.w - 6.0)

    # --------------------------------------------------------------------------
    # 分层渲染：背景氛围层（在文字与模块框之下） + 前景灵动粒子与底部水花层
    # --------------------------------------------------------------------------
    def render_background(self, p: QPainter) -> None:
        w, h = self.w, self.h

        if self.kind == "sun":
            if self.is_day:
                self._paint_sunny_day(p, w, h, strength=1.0)
            else:
                self._paint_clear_night(p, w, h)

        elif self.kind == "partly_cloudy":
            if self.is_day:
                self._paint_sunny_day(p, w, h, strength=0.62)
            else:
                self._paint_clear_night(p, w, h, star_scale=0.55)
            self._paint_drifting_clouds(p)

        elif self.kind == "cloudy":
            # 顶部阴天柔和天光灰蓝晕染
            top_g = QLinearGradient(0, 0, 0, h * 0.42)
            top_g.setColorAt(0.0, QColor(148, 163, 184, 34))
            top_g.setColorAt(1.0, QColor(148, 163, 184, 0))
            p.fillRect(QRectF(0, 0, w, h * 0.42), top_g)
            self._paint_drifting_clouds(p)

        elif self.kind == "fog":
            self._paint_flowing_fog(p, w, h)

        elif self.kind in ("drizzle", "rain", "heavy_rain", "thunder"):
            # 顶部雨云深邃冷蓝氛围 + 底部湿润地面微光反光带
            top_g = QLinearGradient(0, 0, 0, h * 0.36)
            top_a = 44 if self.kind in ("heavy_rain", "thunder") else 28
            top_g.setColorAt(0.0, QColor(86, 152, 210, top_a))
            top_g.setColorAt(1.0, QColor(56, 120, 180, 0))
            p.fillRect(QRectF(0, 0, w, h * 0.36), top_g)

            floor_g = QLinearGradient(0, h - 22.0, 0, h)
            floor_g.setColorAt(0.0, QColor(100, 210, 255, 0))
            floor_g.setColorAt(1.0, QColor(100, 210, 255, 30 if self.kind != "drizzle" else 18))
            p.fillRect(QRectF(0, h - 22.0, w, 22.0), floor_g)

            if self.clouds:
                self._paint_drifting_clouds(p)

            if self.kind == "thunder" and self.flash_alpha > 1.0:
                self._paint_lightning(p, w, h)

            self._paint_raindrops(p, foreground=False)

        elif self.kind == "snow":
            top_g = QLinearGradient(0, 0, 0, h * 0.35)
            top_g.setColorAt(0.0, QColor(210, 235, 255, 34))
            top_g.setColorAt(1.0, QColor(210, 235, 255, 0))
            p.fillRect(QRectF(0, 0, w, h * 0.35), top_g)
            self._paint_snowflakes(p, foreground=False)

    def render_foreground(self, p: QPainter) -> None:
        """在模块卡片之上绘制少量轻盈前景雨雪粒子以及完全无遮挡的底部地面溅水涟漪"""
        if self.kind in ("drizzle", "rain", "heavy_rain", "thunder"):
            self._paint_raindrops(p, foreground=True)
            self._paint_ground_splashes(p)
        elif self.kind == "snow":
            self._paint_snowflakes(p, foreground=True)

    # --------------------------------------------------------------------------
    # 各天气具体艺术绘制实现
    # --------------------------------------------------------------------------
    def _paint_sunny_day(self, p: QPainter, w: float, h: float, strength: float = 1.0) -> None:
        """右上角半轮灿烂暖阳 + 呼吸感斜射光束洒满整个小组件"""
        sun_cx = w - 6.0
        sun_cy = 6.0
        pulse = 0.5 + 0.5 * math.sin(self.t * 1.15)

        # 1) 照亮全卡片的大范围右上角暖阳环境漫射光晕
        big_glow = QRadialGradient(sun_cx, sun_cy, w * 0.98)
        big_glow.setColorAt(0.0, QColor(255, 214, 70, int((78 + 14 * pulse) * strength)))
        big_glow.setColorAt(0.24, QColor(255, 184, 48, int((42 + 8 * pulse) * strength)))
        big_glow.setColorAt(0.58, QColor(255, 159, 10, int(16 * strength)))
        big_glow.setColorAt(1.0, QColor(255, 159, 10, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(big_glow))
        p.drawRect(QRectF(0, 0, w, h))

        # 2) 5 束柔和摇曳的丁达尔斜射阳光光束 (从右上角呈扇形洒向组件中下部)
        beam_specs = [
            (112.0, 14.0, 0.72, 0.0),
            (128.0, 18.0, 0.92, 1.3),
            (144.0, 15.0, 0.85, 2.5),
            (160.0, 13.0, 0.68, 3.8),
            (173.0, 10.0, 0.52, 5.1),
        ]
        for base_deg, spread_deg, len_scale, ph in beam_specs:
            sway_deg = base_deg + math.sin(self.t * 0.55 + ph) * 2.4
            a1 = math.radians(sway_deg - spread_deg * 0.5)
            a2 = math.radians(sway_deg + spread_deg * 0.5)
            ray_len = max(w, h) * len_scale
            p1 = QPointF(sun_cx + math.cos(a1) * ray_len, sun_cy + math.sin(a1) * ray_len)
            p2 = QPointF(sun_cx + math.cos(a2) * ray_len, sun_cy + math.sin(a2) * ray_len)

            beam_path = QPainterPath()
            beam_path.moveTo(sun_cx, sun_cy)
            beam_path.lineTo(p1)
            beam_path.lineTo(p2)
            beam_path.closeSubpath()

            mid_a = (a1 + a2) * 0.5
            b_grad = QLinearGradient(
                sun_cx,
                sun_cy,
                sun_cx + math.cos(mid_a) * ray_len,
                sun_cy + math.sin(mid_a) * ray_len,
            )
            b_alpha = int((24 + 10 * math.sin(self.t * 0.9 + ph)) * strength)
            b_grad.setColorAt(0.0, QColor(255, 236, 153, b_alpha))
            b_grad.setColorAt(0.55, QColor(255, 205, 86, int(b_alpha * 0.35)))
            b_grad.setColorAt(1.0, QColor(255, 190, 60, 0))
            p.setBrush(QBrush(b_grad))
            p.drawPath(beam_path)

        # 3) 右上角半轮明亮太阳球体与日冕光环（自然探出右上角）
        corona_r = (66.0 + 3.5 * pulse) * (0.85 + 0.15 * strength)
        corona = QRadialGradient(sun_cx, sun_cy, corona_r)
        corona.setColorAt(0.0, QColor(255, 252, 225, int(230 * strength)))
        corona.setColorAt(0.42, QColor(255, 214, 10, int(175 * strength)))
        corona.setColorAt(0.72, QColor(255, 159, 10, int(72 * strength)))
        corona.setColorAt(1.0, QColor(255, 149, 0, 0))
        p.setBrush(QBrush(corona))
        p.drawEllipse(QPointF(sun_cx, sun_cy), corona_r, corona_r)

        disc_r = 34.0 + 1.2 * pulse
        disc = QRadialGradient(sun_cx - 4.0, sun_cy + 4.0, disc_r * 1.1)
        disc.setColorAt(0.0, QColor(255, 255, 245, int(242 * strength)))
        disc.setColorAt(0.65, QColor(255, 224, 71, int(215 * strength)))
        disc.setColorAt(1.0, QColor(245, 158, 11, int(165 * strength)))
        p.setBrush(QBrush(disc))
        p.drawEllipse(QPointF(sun_cx, sun_cy), disc_r, disc_r)

        # 4) 阳光里悬浮呼吸的金色微尘光斑
        for xn, yn, mr, ph in self.sun_motes:
            mx = xn * w + math.sin(self.t * 0.45 + ph) * 8.0
            my = yn * h + math.cos(self.t * 0.38 + ph) * 6.0
            ma = int((16 + 16 * (0.5 + 0.5 * math.sin(self.t * 1.2 + ph))) * strength)
            mg = QRadialGradient(mx, my, mr * 2.4)
            mg.setColorAt(0.0, QColor(255, 240, 170, ma))
            mg.setColorAt(1.0, QColor(255, 214, 70, 0))
            p.setBrush(QBrush(mg))
            p.drawEllipse(QPointF(mx, my), mr * 2.4, mr * 2.4)

    def _paint_clear_night(self, p: QPainter, w: float, h: float, star_scale: float = 1.0) -> None:
        """晴朗星夜：右上角柔和月光清辉 + 呼吸闪烁星群"""
        mcx, mcy = w - 34.0, 32.0
        mglow = QRadialGradient(mcx, mcy, w * 0.72)
        mglow.setColorAt(0.0, QColor(186, 230, 253, int(52 * star_scale)))
        mglow.setColorAt(0.35, QColor(125, 211, 252, int(22 * star_scale)))
        mglow.setColorAt(1.0, QColor(56, 189, 248, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(mglow))
        p.drawRect(QRectF(0, 0, w, h))

        # 闪烁星辰
        for xn, yn, sr, ph in self.stars:
            tw = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(self.t * 1.6 + ph))
            sa = int(135 * tw * star_scale)
            p.setBrush(QColor(240, 249, 255, sa))
            p.drawEllipse(QPointF(xn * w, yn * h), sr, sr)

        # 右上角柔和弯月
        r_m = 16.5
        outer = QPainterPath()
        outer.addEllipse(QPointF(mcx, mcy), r_m, r_m)
        cut = QPainterPath()
        cut.addEllipse(QPointF(mcx - r_m * 0.42, mcy - r_m * 0.24), r_m * 0.88, r_m * 0.88)
        cres = outer.subtracted(cut)
        p.setBrush(QColor(248, 250, 252, int(190 * star_scale)))
        p.drawPath(cres)

    def _paint_drifting_clouds(self, p: QPainter) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        for c in self.clouds:
            # 用 3 团柔边径向渐变叠加成自然轻盈的雾化云团，无生硬几何边线
            for ox, oy, rx_s, ry_s, a_mul in (
                (0.0, 0.0, 0.52, 0.50, 1.0),
                (-0.24, 0.08, 0.36, 0.38, 0.82),
                (0.24, 0.06, 0.38, 0.40, 0.85),
            ):
                px_c = c.x + ox * c.w
                py_c = c.y + oy * c.h
                rx = c.w * rx_s
                ry = c.h * ry_s
                cg = QRadialGradient(px_c, py_c, max(rx, ry))
                cg.setColorAt(0.0, QColor(226, 232, 240, int(c.alpha * a_mul)))
                cg.setColorAt(0.6, QColor(203, 213, 225, int(c.alpha * 0.45 * a_mul)))
                cg.setColorAt(1.0, QColor(203, 213, 225, 0))
                p.save()
                p.translate(px_c, py_c)
                p.scale(1.0, ry / max(1.0, rx))
                cg_unit = QRadialGradient(0, 0, rx)
                cg_unit.setColorAt(0.0, QColor(235, 240, 248, int(c.alpha * a_mul)))
                cg_unit.setColorAt(0.55, QColor(203, 213, 225, int(c.alpha * 0.42 * a_mul)))
                cg_unit.setColorAt(1.0, QColor(203, 213, 225, 0))
                p.setBrush(QBrush(cg_unit))
                p.drawEllipse(QPointF(0, 0), rx, rx)
                p.restore()

    def _paint_flowing_fog(self, p: QPainter, w: float, h: float) -> None:
        """丝滑流动的多层柔雾带"""
        p.setPen(Qt.PenStyle.NoPen)
        bands = [
            (68.0, 44.0, 0.55, 26, 0.0),
            (155.0, 56.0, -0.42, 22, 1.8),
            (265.0, 62.0, 0.36, 20, 3.4),
            (395.0, 54.0, -0.48, 18, 5.0),
        ]
        for base_y, band_h, spd, al, ph in bands:
            path = QPainterPath()
            y_top0 = base_y - band_h * 0.5
            path.moveTo(0.0, y_top0)
            steps = 12
            for i in range(steps + 1):
                x = (w / steps) * i
                wave = math.sin(i * 0.55 + self.t * spd + ph) * 9.0
                if i == 0:
                    path.moveTo(x, base_y - band_h * 0.45 + wave)
                else:
                    path.lineTo(x, base_y - band_h * 0.45 + wave)
            for i in range(steps, -1, -1):
                x = (w / steps) * i
                wave = math.sin(i * 0.55 + self.t * spd + ph + 0.9) * 9.0
                path.lineTo(x, base_y + band_h * 0.45 + wave)
            path.closeSubpath()

            fg = QLinearGradient(0, base_y - band_h, 0, base_y + band_h)
            fg.setColorAt(0.0, QColor(226, 232, 240, 0))
            fg.setColorAt(0.5, QColor(226, 232, 240, al))
            fg.setColorAt(1.0, QColor(226, 232, 240, 0))
            p.setBrush(QBrush(fg))
            p.drawPath(path)

    def _paint_lightning(self, p: QPainter, w: float, h: float) -> None:
        fa = int(min(130.0, self.flash_alpha))
        flash_g = QLinearGradient(0, 0, 0, h * 0.75)
        flash_g.setColorAt(0.0, QColor(224, 242, 254, fa))
        flash_g.setColorAt(1.0, QColor(186, 230, 253, 0))
        p.fillRect(QRectF(0, 0, w, h * 0.75), flash_g)

        bolt_a = int(min(245.0, self.flash_alpha * 2.1))
        for p1, p2, seg_w in self.bolt_segments:
            # 外层冰蓝电弧辉光 + 内层纯白电芯
            p.setPen(QPen(QColor(100, 210, 255, int(bolt_a * 0.55)), seg_w * 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(p1, p2)
            p.setPen(QPen(QColor(255, 255, 255, bolt_a), seg_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(p1, p2)

    def _paint_raindrops(self, p: QPainter, foreground: bool) -> None:
        for d in self.raindrops:
            if d.fg != foreground:
                continue
            dx = -d.vx * (d.length / max(1.0, d.vy))
            dy = -d.length
            tail_pt = QPointF(d.x + dx, d.y + dy)
            head_pt = QPointF(d.x, d.y)

            rg = QLinearGradient(tail_pt, head_pt)
            rg.setColorAt(0.0, QColor(145, 222, 255, 0))
            rg.setColorAt(1.0, QColor(175, 232, 255, d.alpha))
            p.setPen(QPen(QBrush(rg), d.thickness, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(tail_pt, head_pt)

    def _paint_ground_splashes(self, p: QPainter) -> None:
        """组件最底部地面：透视椭圆水圈涟漪 + 弹起飞溅的小水珠"""
        p.setBrush(Qt.BrushStyle.NoBrush)
        for rp in self.ripples:
            ry = rp.rx * 0.25
            pen = QPen(QColor(165, 232, 255, int(rp.alpha)), 1.05)
            p.setPen(pen)
            p.drawEllipse(QPointF(rp.x, rp.y), rp.rx, ry)

        p.setPen(Qt.PenStyle.NoPen)
        for bd in self.beads:
            p.setBrush(QColor(195, 240, 255, int(bd.alpha)))
            p.drawEllipse(QPointF(bd.x, bd.y), bd.r, bd.r)

    def _paint_snowflakes(self, p: QPainter, foreground: bool) -> None:
        """漫天飘雪，落入组件底部 46px 区间时平滑消融淡出消失"""
        fade_zone = 46.0
        for sf in self.snowflakes:
            if sf.fg != foreground:
                continue
            dist_bottom = (self.h - 4.0) - sf.y
            if dist_bottom <= 0.0:
                continue
            fade = min(1.0, dist_bottom / fade_zone)
            cur_alpha = int(sf.alpha * fade)
            if cur_alpha < 5:
                continue
            cur_r = sf.r * (0.45 + 0.55 * fade)

            # 柔和边缘雪花球体
            sg = QRadialGradient(sf.x, sf.y, cur_r * 1.45)
            sg.setColorAt(0.0, QColor(255, 255, 255, cur_alpha))
            sg.setColorAt(0.55, QColor(224, 242, 254, int(cur_alpha * 0.65)))
            sg.setColorAt(1.0, QColor(224, 242, 254, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(sg))
            p.drawEllipse(QPointF(sf.x, sf.y), cur_r * 1.45, cur_r * 1.45)

            # 较大前景雪花附带精致六角冰晶微芒
            if sf.crystalline and cur_alpha > 60:
                pen = QPen(QColor(255, 255, 255, int(cur_alpha * 0.55)), 0.85, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                arm = cur_r * 0.95
                rot = self.t * 0.6 + sf.phase
                for k in range(3):
                    ang = rot + k * (math.pi / 3.0)
                    ca, sa = math.cos(ang) * arm, math.sin(ang) * arm
                    p.drawLine(QPointF(sf.x - ca, sf.y - sa), QPointF(sf.x + ca, sf.y + sa))
