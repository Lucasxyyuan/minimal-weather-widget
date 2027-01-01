# -*- coding: utf-8 -*-
"""
极简风 · Windows 桌面时钟与天气预警挂件
核心特性：
1. 顶部左右对称基线排版：左侧大号实时时间 + 可点击公/农历日期 + 星期；右侧右对齐天气大图标 + 实时大温度 + 体感温差/穿衣提示
2. 光标自然跟随 48 小时平滑视窗：页面始终清爽展示 24 小时，无需点击抓取，鼠标从左向右自然滑过即以 60fps 丝滑平移浏览最多 48 小时天气，移开自动平滑归位
3. 非模态独立置顶设置面板：定位与城市搜索全异步线程化，彻底杜绝因挂件桌面置底导致设置弹窗藏在后台或卡死的问题
4. 独立【明天天气详情】模块 + 极简横向多日温度区间滑轨 + 纯正桌面底层固定（永不浮于 App 上方）
"""

from __future__ import annotations

import argparse
import copy
import ctypes
from ctypes import wintypes
from datetime import datetime
import gc
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_D_TEMP = Path(r"D:\Program Files\antigravity\temp")
if _D_TEMP.exists():
    os.environ.setdefault("TEMP", str(_D_TEMP))
    os.environ.setdefault("TMP", str(_D_TEMP))

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSlider,
    QSystemTrayIcon,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

import lunar_calendar as lc
import weather_engine as we
from ui_icons import ACCENT_CYAN, ACCENT_SUN, create_tray_icon, draw_minimal_umbrella, draw_weather_icon
from weather_fx import WeatherSceneFX


# ==============================================================================
# Win32 API：桌面最底层贴附 (HWND_BOTTOM) + 设置窗置顶唤醒 + 低内存回收
# ==============================================================================
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

HWND_BOTTOM = wintypes.HWND(1)
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040

WEEKDAY_FULL_CN = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

if sys.platform == "win32":
    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32
    _psapi = ctypes.windll.psapi

    _GetWindowLongPtrW = getattr(_user32, "GetWindowLongPtrW", _user32.GetWindowLongW)
    _SetWindowLongPtrW = getattr(_user32, "SetWindowLongPtrW", _user32.SetWindowLongW)
    _GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _SetWindowLongPtrW.restype = ctypes.c_ssize_t

    _SetWindowPos = _user32.SetWindowPos
    _SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    _SetWindowPos.restype = wintypes.BOOL

    _GetCurrentProcess = _kernel32.GetCurrentProcess
    _GetCurrentProcess.restype = wintypes.HANDLE
    _EmptyWorkingSet = _psapi.EmptyWorkingSet
    _EmptyWorkingSet.argtypes = [wintypes.HANDLE]
    _EmptyWorkingSet.restype = wintypes.BOOL


def sync_win32_desktop_layer(hwnd: int, click_through: bool) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    try:
        w_handle = wintypes.HWND(hwnd)
        ex_style = _GetWindowLongPtrW(w_handle, GWL_EXSTYLE)
        ex_style |= WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if click_through:
            ex_style |= WS_EX_TRANSPARENT
        else:
            ex_style &= ~WS_EX_TRANSPARENT
        _SetWindowLongPtrW(w_handle, GWL_EXSTYLE, ex_style)
        _SetWindowPos(
            w_handle,
            HWND_BOTTOM,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
    except Exception:
        pass


def keep_at_desktop_bottom(hwnd: int) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    try:
        _SetWindowPos(wintypes.HWND(hwnd), HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    except Exception:
        pass


def bring_dialog_to_topmost(hwnd: int) -> None:
    """确保非模态设置窗口立刻显示在屏幕最前方，绝不被其他应用遮挡"""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        _SetWindowPos(wintypes.HWND(hwnd), HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
    except Exception:
        pass


def trim_process_memory() -> None:
    gc.collect()
    if sys.platform == "win32":
        try:
            _EmptyWorkingSet(_GetCurrentProcess())
        except Exception:
            pass


# ==============================================================================
# 异步工作线程：天气拉取 / IP 定位 / 城市搜索（全异步，UI 永不卡顿）
# ==============================================================================
class WeatherFetchWorker(QThread):
    succeeded = pyqtSignal(dict, dict)
    failed = pyqtSignal(str)

    def __init__(self, cfg: Dict[str, Any], do_relocate: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.cfg = dict(cfg)
        self.do_relocate = do_relocate

    def run(self) -> None:
        try:
            loc = {
                "city_name": self.cfg.get("city_name", "武汉"),
                "admin1": self.cfg.get("admin1", "湖北"),
                "latitude": float(self.cfg.get("latitude", 30.5833)),
                "longitude": float(self.cfg.get("longitude", 114.2667)),
            }
            if self.do_relocate:
                detected = we.detect_location()
                if detected and detected.get("city_name"):
                    loc = detected

            raw = we.fetch_raw_weather(loc["latitude"], loc["longitude"])
            self.succeeded.emit(raw, loc)
        except Exception as exc:
            self.failed.emit(str(exc))


class LocateWorker(QThread):
    located = pyqtSignal(dict)

    def run(self) -> None:
        self.located.emit(we.detect_location())


class CitySearchWorker(QThread):
    found = pyqtSignal(list)

    def __init__(self, keyword: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.keyword = keyword

    def run(self) -> None:
        self.found.emit(we.search_cities(self.keyword))


# ==============================================================================
# 非模态独立置顶设置面板（0阻塞、异步定位与搜索，绝不卡住主挂件）
# ==============================================================================
class SettingsDialog(QDialog):
    settings_saved = pyqtSignal(dict)

    def __init__(self, cfg: Dict[str, Any]):
        super().__init__(None)
        self.setWindowTitle("天气挂件设置")
        self.setFixedWidth(396)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        self.cfg = copy.deepcopy(cfg)
        self.selected_loc: Optional[Dict[str, Any]] = None
        self.loc_worker: Optional[LocateWorker] = None
        self.search_worker: Optional[CitySearchWorker] = None

        self.setStyleSheet(
            """
            QDialog { background-color: #1C1C1E; color: #F5F5F7; font-family: 'Microsoft YaHei'; }
            QLabel { color: #D1D1D6; font-size: 12px; }
            QLineEdit, QDoubleSpinBox, QComboBox {
                background-color: #2C2C2E; color: #FFFFFF; border: 1px solid #3A3A3C;
                border-radius: 7px; padding: 4px 8px; font-size: 12px;
            }
            QListWidget {
                background-color: #2C2C2E; color: #FFFFFF; border: 1px solid #3A3A3C;
                border-radius: 7px; font-size: 12px; padding: 2px;
            }
            QListWidget::item { padding: 4px 6px; border-radius: 5px; }
            QListWidget::item:selected { background-color: #0A84FF; color: #FFFFFF; }
            QPushButton {
                background-color: #2C2C2E; color: #F5F5F7; border: 1px solid #48484A;
                border-radius: 7px; padding: 4px 11px; font-size: 12px;
            }
            QPushButton:hover { background-color: #3A3A3C; }
            QPushButton#primaryBtn { background-color: #0A84FF; color: #FFFFFF; border-color: #0A84FF; font-weight: 600; }
            QCheckBox { color: #E5E5EA; font-size: 12px; spacing: 6px; }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        cur_city = f"{self.cfg.get('city_name', '武汉')} · {self.cfg.get('admin1', '')}".strip(" ·")
        self.cur_loc_lbl = QLabel(f"当前城市：{cur_city}")
        self.cur_loc_lbl.setStyleSheet("color: #FFFFFF; font-size: 12.5px; font-weight: 700;")
        root.addWidget(self.cur_loc_lbl)

        auto_row = QHBoxLayout()
        self.auto_chk = QCheckBox("启动时自动根据国内 IP 定位")
        self.auto_chk.setChecked(bool(self.cfg.get("auto_locate", True)))
        self.auto_btn = QPushButton("立即定位")
        self.auto_btn.clicked.connect(self._on_detect_now)
        auto_row.addWidget(self.auto_chk, 1)
        auto_row.addWidget(self.auto_btn, 0)
        root.addLayout(auto_row)

        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索城市切换（如：武汉、北京、上海、杭州）")
        self.search_input.returnPressed.connect(self._on_search_city)
        self.search_btn = QPushButton("搜索")
        self.search_btn.clicked.connect(self._on_search_city)
        search_row.addWidget(self.search_input, 1)
        search_row.addWidget(self.search_btn, 0)
        root.addLayout(search_row)

        self.city_list = QListWidget()
        self.city_list.setFixedHeight(82)
        self.city_list.itemClicked.connect(self._on_city_clicked)
        root.addWidget(self.city_list)

        preset_row = QHBoxLayout()
        b_south = QPushButton("南方湿冷标准 (≤2° / 降5°)")
        b_north = QPushButton("北方严寒标准 (≤-5° / 降6°)")
        b_south.clicked.connect(lambda: (self.cold_spin.setValue(2.0), self.drop_spin.setValue(5.0)))
        b_north.clicked.connect(lambda: (self.cold_spin.setValue(-5.0), self.drop_spin.setValue(6.0)))
        preset_row.addWidget(b_south)
        preset_row.addWidget(b_north)
        root.addLayout(preset_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(7)

        grid.addWidget(QLabel("严寒最低温线 (°C)："), 0, 0)
        self.cold_spin = QDoubleSpinBox()
        self.cold_spin.setRange(-35.0, 15.0)
        self.cold_spin.setDecimals(1)
        self.cold_spin.setValue(float(self.cfg.get("cold_threshold_c", 2.0)))
        grid.addWidget(self.cold_spin, 0, 1)

        grid.addWidget(QLabel("单日骤降温差 (°C)："), 1, 0)
        self.drop_spin = QDoubleSpinBox()
        self.drop_spin.setRange(2.0, 20.0)
        self.drop_spin.setDecimals(1)
        self.drop_spin.setValue(float(self.cfg.get("temp_drop_threshold_c", 5.0)))
        grid.addWidget(self.drop_spin, 1, 1)

        grid.addWidget(QLabel("毛玻璃不透明度："), 2, 0)
        op_row = QHBoxLayout()
        self.op_slider = QSlider(Qt.Orientation.Horizontal)
        self.op_slider.setRange(50, 100)
        self.op_slider.setValue(int(round(float(self.cfg.get("opacity", 0.88)) * 100)))
        self.op_lbl = QLabel(f"{self.op_slider.value()}%")
        self.op_lbl.setFixedWidth(36)
        self.op_slider.valueChanged.connect(lambda v: self.op_lbl.setText(f"{v}%"))
        op_row.addWidget(self.op_slider, 1)
        op_row.addWidget(self.op_lbl, 0)
        grid.addLayout(op_row, 2, 1)

        grid.addWidget(QLabel("定时更新间隔："), 3, 0)
        self.refresh_combo = QComboBox()
        for m in (10, 15, 30, 60):
            self.refresh_combo.addItem(f"每 {m} 分钟自动更新", m)
        idx = self.refresh_combo.findData(int(self.cfg.get("refresh_minutes", 15)))
        self.refresh_combo.setCurrentIndex(idx if idx >= 0 else 1)
        grid.addWidget(self.refresh_combo, 3, 1)
        root.addLayout(grid)

        self.autostart_chk = QCheckBox("开机自动启动挂件（零 C 盘文件写入）")
        self.autostart_chk.setChecked(we.is_autostart_enabled())
        root.addWidget(self.autostart_chk)

        self.notify_chk = QCheckBox("有雨需带伞或有恶劣天气时发送系统通知")
        self.notify_chk.setChecked(bool(self.cfg.get("desktop_notify", True)))
        root.addWidget(self.notify_chk)

        btns = QHBoxLayout()
        btns.addStretch(1)
        b_cancel = QPushButton("取消")
        b_save = QPushButton("保存生效")
        b_save.setObjectName("primaryBtn")
        b_cancel.clicked.connect(self.close)
        b_save.clicked.connect(self._on_save)
        btns.addWidget(b_cancel)
        btns.addWidget(b_save)
        root.addLayout(btns)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(10, lambda: bring_dialog_to_topmost(int(self.winId())))

    def _on_detect_now(self) -> None:
        if self.loc_worker is not None and self.loc_worker.isRunning():
            return
        self.cur_loc_lbl.setText("正在后台自动定位…")
        self.auto_btn.setEnabled(False)
        self.loc_worker = LocateWorker(self)
        self.loc_worker.located.connect(self._on_locate_done)
        self.loc_worker.start()

    def _on_locate_done(self, loc: Dict[str, Any]) -> None:
        self.auto_btn.setEnabled(True)
        self.selected_loc = loc
        self.auto_chk.setChecked(True)
        self.cur_loc_lbl.setText(f"已定位：{loc['city_name']} · {loc.get('admin1', '')}")

    def _on_search_city(self) -> None:
        kw = self.search_input.text().strip()
        if not kw:
            return
        if self.search_worker is not None and self.search_worker.isRunning():
            return
        self.city_list.clear()
        loading_item = QListWidgetItem("正在搜索城市…")
        loading_item.setFlags(Qt.ItemFlag.NoItemFlags)
        self.city_list.addItem(loading_item)
        self.search_btn.setEnabled(False)
        self.search_worker = CitySearchWorker(kw, self)
        self.search_worker.found.connect(self._on_search_done)
        self.search_worker.start()

    def _on_search_done(self, res: List[Dict[str, Any]]) -> None:
        self.search_btn.setEnabled(True)
        self.city_list.clear()
        if not res:
            it = QListWidgetItem("未找到匹配城市")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.city_list.addItem(it)
            return
        for r in res:
            it = QListWidgetItem(f"{r['name']} · {r.get('admin1', '')} {r.get('country', '')}".strip())
            it.setData(Qt.ItemDataRole.UserRole, r)
            self.city_list.addItem(it)

    def _on_city_clicked(self, item: QListWidgetItem) -> None:
        d = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(d, dict):
            return
        self.selected_loc = {
            "city_name": d["name"],
            "admin1": d.get("admin1", ""),
            "latitude": float(d["latitude"]),
            "longitude": float(d["longitude"]),
        }
        self.auto_chk.setChecked(False)
        self.cur_loc_lbl.setText(f"已选定：{d['name']} · {d.get('admin1', '')}")

    def _on_save(self) -> None:
        self.cfg["auto_locate"] = self.auto_chk.isChecked()
        if self.selected_loc:
            self.cfg.update(self.selected_loc)
        self.cfg["cold_threshold_c"] = round(self.cold_spin.value(), 1)
        self.cfg["temp_drop_threshold_c"] = round(self.drop_spin.value(), 1)
        self.cfg["opacity"] = round(self.op_slider.value() / 100.0, 2)
        self.cfg["refresh_minutes"] = int(self.refresh_combo.currentData())
        self.cfg["desktop_notify"] = self.notify_chk.isChecked()
        we.set_autostart_enabled(self.autostart_chk.isChecked())
        self.settings_saved.emit(copy.deepcopy(self.cfg))
        self.close()


# ==============================================================================
# 极简风主挂件
# ==============================================================================
class MinimalWeatherWidget(QWidget):
    CARD_W = 408
    CARD_H = 558
    PAD_X = 17

    def __init__(
        self,
        demo_rain: bool = False,
        screenshot_path: Optional[str] = None,
        initial_pan_h: float = 0.0,
        force_lunar: Optional[bool] = None,
        fx_override: Optional[str] = None,
    ):
        super().__init__()
        self.cfg = we.load_config()
        if self.cfg.get("always_on_top"):
            self.cfg["always_on_top"] = False
            we.save_config(self.cfg)
        if force_lunar is not None:
            self.cfg["show_lunar"] = force_lunar

        self.raw_data: Optional[Dict[str, Any]] = we.load_cached_weather()
        self.summary: Optional[Dict[str, Any]] = None
        self.worker: Optional[WeatherFetchWorker] = None
        self.settings_dlg: Optional[SettingsDialog] = None

        self.demo_mode = demo_rain
        self.fx_preview_mode: str = fx_override or ("rain" if demo_rain else "auto")
        self.screenshot_path = screenshot_path
        self.is_syncing = False
        self._last_notified_sig = ""
        self._last_hour_bucket = time.localtime().tm_hour
        self._last_clock_hm = datetime.now().strftime("%H:%M")

        self.scene_fx = WeatherSceneFX(self.CARD_W, self.CARD_H)

        # 光标自然跟随 48 小时平滑滑动状态（无需点击抓取）
        self.drag_offset: Optional[QPoint] = None
        self.hover_btn: Optional[str] = None
        self.hover_date: bool = False
        self.cursor_chart_u: Optional[float] = None      # 鼠标在图表内的归一化横坐标 0.0 .. 1.0
        self.hover_global_idx: Optional[int] = None      # 当前光标指向的全局小时 0 .. 47
        self.hour_pan_offset: float = float(max(0.0, min(24.0, initial_pan_h)))
        self.target_pan_offset: float = self.hour_pan_offset

        self.btn_rects: Dict[str, QRectF] = {}
        self.date_hit_rect = QRectF()
        self.hourly_chart_rect = QRectF()
        self.advisory_rect = QRectF()
        self.advisory_tip = ""
        self.day_hit_rects: List[Tuple[QRectF, str]] = []

        self.setFixedSize(self.CARD_W, self.CARD_H)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._apply_window_state(initial=True)

        self._setup_tray()
        self._restore_position()

        if self.raw_data:
            self._rebuild_summary(self.raw_data, allow_notify=False)

        # 30fps 全卡片动态天气粒子与光影定时器（关闭特效时自动停表保持 0% CPU）
        self.fx_timer = QTimer(self)
        self.fx_timer.setInterval(33)
        self.fx_timer.timeout.connect(self._on_fx_tick)
        self._update_fx_timer_state()

        # 60fps 阻尼平滑跟随动画定时器（仅在光标滑过图表过渡期间启动，静止时自动停表保持 0% CPU）
        self.glide_timer = QTimer(self)
        self.glide_timer.setInterval(16)
        self.glide_timer.timeout.connect(self._on_glide_step)

        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self._on_clock_tick)
        self.clock_timer.start(1000)

        self.heartbeat_timer = QTimer(self)
        self.heartbeat_timer.timeout.connect(self._on_heartbeat)
        self.heartbeat_timer.start(60 * 1000)

        QTimer.singleShot(80, lambda: self.refresh_weather(relocate=bool(self.cfg.get("auto_locate", True))))

    # --------------------------------------------------------------------------
    # 桌面最底层固定 & 鼠标穿透控制
    # --------------------------------------------------------------------------
    def _build_flags(self) -> Qt.WindowType:
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnBottomHint
        )
        if self.cfg.get("click_through", False):
            flags |= Qt.WindowType.WindowTransparentForInput
        return flags

    def _apply_window_state(self, initial: bool = False) -> None:
        ct = bool(self.cfg.get("click_through", False))
        pos = self.pos() if not initial else None

        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, ct)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowFlags(self._build_flags())

        if pos is not None:
            self.move(pos)

        if not initial:
            self.show()
            hwnd = int(self.winId())
            sync_win32_desktop_layer(hwnd, ct)
            if not ct:
                self.hover_btn = None
                self.cursor_chart_u = None
                self.hover_global_idx = None
                self.setMouseTracking(True)
            self.repaint()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        sync_win32_desktop_layer(int(self.winId()), bool(self.cfg.get("click_through", False)))

    def _restore_position(self) -> None:
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else None
        px, py = self.cfg.get("pos_x"), self.cfg.get("pos_y")
        if isinstance(px, int) and isinstance(py, int) and avail:
            x = max(avail.left() - 60, min(px, avail.right() - 100))
            y = max(avail.top(), min(py, avail.bottom() - 100))
            self.move(x, y)
        elif avail:
            self.move(avail.right() - self.width() - 26, avail.top() + 30)

    def _on_fx_tick(self) -> None:
        if not self.isVisible() or not self.cfg.get("dynamic_fx", True):
            return
        self.scene_fx.step(0.033)
        self.update()

    def _update_fx_timer_state(self) -> None:
        if self.cfg.get("dynamic_fx", True):
            if not self.fx_timer.isActive():
                self.fx_timer.start()
        else:
            if self.fx_timer.isActive():
                self.fx_timer.stop()

    def _sync_fx_scene_from_summary(self, summary: Dict[str, Any]) -> None:
        mode = self.fx_preview_mode
        if mode == "auto":
            ts = summary["temp_summary"]
            self.scene_fx.set_scene(ts["icon_kind"], ts["is_day"])
        elif mode == "sun_day":
            self.scene_fx.set_scene("sun", True)
        elif mode == "sun_night":
            self.scene_fx.set_scene("sun", False)
        else:
            self.scene_fx.set_scene(mode, True)

    def _on_clock_tick(self) -> None:
        cur_hm = datetime.now().strftime("%H:%M")
        if cur_hm != self._last_clock_hm:
            self._last_clock_hm = cur_hm
            self.update()

    def _on_heartbeat(self) -> None:
        now_ts = time.time()
        interval_sec = max(5, int(self.cfg.get("refresh_minutes", 15))) * 60
        fetched_ts = float((self.raw_data or {}).get("_fetched_ts") or 0.0)
        if now_ts - fetched_ts >= interval_sec:
            self.refresh_weather(relocate=False)
            return

        cur_h = time.localtime().tm_hour
        if cur_h != self._last_hour_bucket and self.raw_data:
            self._last_hour_bucket = cur_h
            self._rebuild_summary(self.raw_data, allow_notify=False)

    # --------------------------------------------------------------------------
    # 60fps 光标跟随平滑阻尼推进
    # --------------------------------------------------------------------------
    def _set_target_pan(self, target: float) -> None:
        max_pan = float(self._max_pan_hours())
        self.target_pan_offset = max(0.0, min(max_pan, target))
        if abs(self.target_pan_offset - self.hour_pan_offset) > 0.015:
            if not self.glide_timer.isActive():
                self.glide_timer.start()
        else:
            self.hour_pan_offset = self.target_pan_offset

    def _on_glide_step(self) -> None:
        diff = self.target_pan_offset - self.hour_pan_offset
        if abs(diff) <= 0.02:
            self.hour_pan_offset = self.target_pan_offset
            self.glide_timer.stop()
        else:
            self.hour_pan_offset += diff * 0.28

        # 同步更新当前光标指向的精确全局小时
        if self.cursor_chart_u is not None and self.summary:
            h48 = self.summary.get("hourly_48") or []
            if h48:
                g_idx = int(round(self.hour_pan_offset + self.cursor_chart_u * 23.0))
                self.hover_global_idx = max(0, min(len(h48) - 1, g_idx))
        self.update()

    # --------------------------------------------------------------------------
    # 数据同步与摘要构建
    # --------------------------------------------------------------------------
    def refresh_weather(self, relocate: bool = False) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        self.is_syncing = True
        self.update()
        self.worker = WeatherFetchWorker(self.cfg, do_relocate=relocate, parent=self)
        self.worker.succeeded.connect(self._on_fetch_ok)
        self.worker.failed.connect(self._on_fetch_err)
        self.worker.finished.connect(self._cleanup_worker)
        self.worker.start()

    def _cleanup_worker(self) -> None:
        if self.worker is not None:
            self.worker.deleteLater()
            self.worker = None
        QTimer.singleShot(300, trim_process_memory)

    def _on_fetch_ok(self, raw: Dict[str, Any], loc: Dict[str, Any]) -> None:
        self.is_syncing = False
        self.cfg["city_name"] = loc["city_name"]
        self.cfg["admin1"] = loc.get("admin1", "")
        self.cfg["latitude"] = loc["latitude"]
        self.cfg["longitude"] = loc["longitude"]
        we.save_config(self.cfg)
        we.save_cached_weather(raw)
        self.raw_data = raw
        self._last_hour_bucket = time.localtime().tm_hour
        self._rebuild_summary(raw, allow_notify=True)

        if self.screenshot_path:
            QTimer.singleShot(200, self._capture_and_exit)

    def _on_fetch_err(self, _err: str) -> None:
        self.is_syncing = False
        self.update()
        if self.screenshot_path:
            QTimer.singleShot(200, self._capture_and_exit)

    def _rebuild_summary(self, raw: Dict[str, Any], allow_notify: bool = False) -> None:
        summary = we.analyze_weather(raw, self.cfg)

        if self.fx_preview_mode != "auto":
            summary = copy.deepcopy(summary)
            preset_map = {
                "sun_day": ("晴", "sun", True, False, "今日阳光明媚 · 无需带伞", "紫外线适中"),
                "sun_night": ("晴夜", "sun", False, False, "今夜晴朗无雨 · 无需带伞", "夜间微凉"),
                "partly_cloudy": ("多云", "partly_cloudy", True, False, "多云天气 · 无需带伞", "体感舒适"),
                "cloudy": ("阴", "cloudy", True, False, "阴天无雨 · 无需带伞", "云层较厚"),
                "fog": ("浓雾", "fog", True, False, "有雾能见度低 · 注意慢行", "湿度较高"),
                "rain": ("中雨", "rain", True, True, "正在中雨 · 出门务必带伞", "约 18:00 渐停"),
                "heavy_rain": ("大雨", "heavy_rain", True, True, "大雨倾盆 · 出门务必带伞", "注意防雨防积水"),
                "thunder": ("雷阵雨", "thunder", True, True, "雷阵雨 · 务必带伞注意防雷", "短时强降水"),
                "snow": ("小雪", "snow", True, True, "正在飘雪 · 出门带伞注意防滑", "路面湿冷"),
            }
            if self.fx_preview_mode in preset_map:
                w_lbl, w_ico, is_d, need_u, u_title, u_right = preset_map[self.fx_preview_mode]
                summary["temp_summary"]["weather_label"] = w_lbl
                summary["temp_summary"]["icon_kind"] = w_ico
                summary["temp_summary"]["is_day"] = is_d
                summary["umbrella"]["need_umbrella"] = need_u
                summary["umbrella"]["status"] = "raining_now" if need_u else "no_rain"
                summary["umbrella"]["title"] = u_title
                summary["umbrella"]["right_note"] = u_right

        self.summary = summary
        self._sync_fx_scene_from_summary(summary)
        umb = summary["umbrella"]
        ts = summary["temp_summary"]
        city = self.cfg.get("city_name", "武汉")
        self.tray.setIcon(create_tray_icon(umb["need_umbrella"], umb["status"], ts["temp"]))

        ct_note = "\n[当前已开启鼠标穿透 · 双击托盘图标可立即解除]" if self.cfg.get("click_through") else ""
        tip = f"{city} {ts['temp']:.1f}°C ({ts['weather_label']})\n{umb['title']}\n最近同步：{summary['updated_time']}{ct_note}"
        self.tray.setToolTip(tip[:240])
        self.update()

        if allow_notify and self.cfg.get("desktop_notify", True) and not self.demo_mode:
            alerts = summary.get("alerts", [])
            if umb["need_umbrella"] or any(a["level"] in ("high", "medium") for a in alerts):
                sig = f"{umb['status']}|{alerts[0]['tag'] if alerts else ''}"
                if sig != self._last_notified_sig:
                    self._last_notified_sig = sig
                    body = f"{umb['title']}（{umb['right_note']}）"
                    if alerts:
                        body += f"\n近期留意：{' · '.join(a['tag'] for a in alerts[:3])}"
                    self.tray.showMessage(
                        f"{city} {ts['temp']:.1f}°C · 天气提醒",
                        body,
                        QSystemTrayIcon.MessageIcon.Information,
                        4000,
                    )

    # --------------------------------------------------------------------------
    # 极简风单画布渲染
    # --------------------------------------------------------------------------
    @staticmethod
    def _font(pt: float, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
        f = QFont("Microsoft YaHei")
        f.setPointSizeF(pt)
        f.setWeight(weight)
        f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        return f

    @staticmethod
    def _draw_header_glyph(p: QPainter, rect: QRectF, kind: str, color: QColor, active: bool = False) -> None:
        p.save()
        cx, cy = rect.center().x(), rect.center().y()
        pen = QPen(color, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        if kind == "refresh":
            p.drawArc(QRectF(cx - 4.6, cy - 4.6, 9.2, 9.2), 45 * 16, 285 * 16)
            arr = QPainterPath()
            arr.moveTo(cx + 2.0, cy - 5.0)
            arr.lineTo(cx + 5.0, cy - 4.4)
            arr.lineTo(cx + 4.0, cy - 1.6)
            p.drawPath(arr)
        elif kind == "pin":
            if active:
                p.setBrush(color)
            p.drawRoundedRect(QRectF(cx - 3.0, cy - 5.0, 6.0, 5.0), 1.5, 1.5)
            p.drawLine(QPointF(cx - 4.6, cy + 0.5), QPointF(cx + 4.6, cy + 0.5))
            p.drawLine(QPointF(cx, cy + 0.8), QPointF(cx, cy + 5.4))
        elif kind == "settings":
            p.drawLine(QPointF(cx - 5.0, cy - 2.5), QPointF(cx + 5.0, cy - 2.5))
            p.drawLine(QPointF(cx - 5.0, cy + 2.5), QPointF(cx + 5.0, cy + 2.5))
            p.setBrush(QColor(30, 30, 32))
            p.drawEllipse(QPointF(cx - 1.7, cy - 2.5), 1.9, 1.9)
            p.drawEllipse(QPointF(cx + 1.9, cy + 2.5), 1.9, 1.9)
        p.restore()

    @staticmethod
    def _draw_module_box(p: QPainter, rect: QRectF, highlight_cyan: bool = False) -> None:
        if highlight_cyan:
            p.setPen(QPen(QColor(100, 210, 255, 88), 1.0))
            p.setBrush(QColor(100, 210, 255, 24))
        else:
            p.setPen(QPen(QColor(255, 255, 255, 16), 0.8))
            p.setBrush(QColor(255, 255, 255, 13))
        p.drawRoundedRect(rect, 12.0, 12.0)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w, h = float(self.width()), float(self.height())
        px = float(self.PAD_X)
        inner_w = w - 2 * px

        c_white = QColor(255, 255, 255, 252)
        c_sec = QColor(255, 255, 255, 215)
        c_ter = QColor(255, 255, 255, 124)
        c_dim = QColor(255, 255, 255, 82)
        c_div = QColor(255, 255, 255, 18)

        # 1. 外层极简深空灰毛玻璃 + 全卡片沉浸式动态天气背景层（严格裁剪在 20px 圆角内）
        opacity = float(self.cfg.get("opacity", 0.88))
        alpha = int(max(125, min(248, round(opacity * 240))))
        bg = QLinearGradient(0, 0, 0, h)
        bg.setColorAt(0.0, QColor(30, 30, 32, alpha))
        bg.setColorAt(1.0, QColor(20, 20, 22, min(252, alpha + 8)))

        card_rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        card_path = QPainterPath()
        card_path.addRoundedRect(card_rect, 20.0, 20.0)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(bg))
        p.drawPath(card_path)

        fx_on = bool(self.cfg.get("dynamic_fx", True))
        if fx_on:
            p.save()
            p.setClipPath(card_path)
            self.scene_fx.render_background(p)
            p.restore()

        # 2. 顶部极简辅助栏：左侧定位城市胶囊 <──> 右侧刷新 / 固定桌面 / 设置
        self.btn_rects.clear()
        city = self.cfg.get("city_name", "武汉")
        prov = self.cfg.get("admin1", "")
        city_label = f"{city} · {prov}" if (prov and prov != city) else city
        if self.fx_preview_mode != "auto" and not self.screenshot_path:
            city_label += " (特效预览)"

        p.setFont(self._font(8.8, QFont.Weight.DemiBold))
        city_w = QFontMetricsF(p.font()).horizontalAdvance(city_label) + 12.0
        city_rect = QRectF(px - 4.0, 10.0, city_w, 20.0)
        self.btn_rects["city"] = city_rect
        if self.hover_btn == "city":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 22))
            p.drawRoundedRect(city_rect, 6.0, 6.0)
        p.setPen(c_sec if self.hover_btn != "city" else c_white)
        p.drawText(city_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, f"  {city_label}")

        if self.is_syncing:
            upd_str = "天气更新中…"
        elif self.summary:
            upd_str = f"天气更新于 {self.summary['updated_time']}"
        else:
            upd_str = ""

        if upd_str:
            p.setFont(self._font(7.6))
            p.setPen(QColor(255, 255, 255, 108))
            p.drawText(
                QRectF(city_rect.right() + 6.0, 10.0, 165.0, 20.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                upd_str,
            )

        # 右上角控制按钮附带柔和半透暗底胶囊，确保晴天右上角暖阳照耀时图标依然清晰锐利
        pill_bg_alpha = 115 if (fx_on and self.scene_fx.kind == "sun" and self.scene_fx.is_day) else 42
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(18, 18, 22, pill_bg_alpha))
        p.drawRoundedRect(QRectF(w - px - 72.0, 8.5, 75.0, 23.0), 8.0, 8.0)

        bx = w - px - 21.0
        for key in ("settings", "pin", "refresh"):
            r_btn = QRectF(bx, 10.0, 21.0, 20.0)
            self.btn_rects[key] = r_btn
            is_hov = self.hover_btn == key
            is_act = key == "pin" and bool(self.cfg.get("locked", False))
            if is_hov or is_act:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 38 if is_act else 24))
                p.drawRoundedRect(r_btn, 6.0, 6.0)
            self._draw_header_glyph(p, r_btn, key, c_white if (is_hov or is_act) else c_sec, is_act)
            bx -= 24.0

        # 3. 顶部左右对称基线区 (Left: 大时间 + 日期/农历 + 星期  <──对称基线──>  Right: 大图标+大温度 + 高低温体感 + 温差穿衣)
        now_dt = datetime.now()
        hm_str = now_dt.strftime("%H:%M")

        # [基线 1: 大数字行 y = 32 .. 77] 左侧大号时钟
        p.setFont(self._font(32.0, QFont.Weight.Normal))
        p.setPen(c_white)
        p.drawText(
            QRectF(px - 1.0, 31.0, 165.0, 46.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            hm_str,
        )

        # 左侧日期与星期点击热区
        self.date_hit_rect = QRectF(px - 4.0, 78.0, 162.0, 38.0)
        if self.hover_date:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 16))
            p.drawRoundedRect(self.date_hit_rect, 7.0, 7.0)

        show_lunar = bool(self.cfg.get("show_lunar", False))
        lunar_info = lc.solar_to_lunar(now_dt.date())
        wk_str = WEEKDAY_FULL_CN[now_dt.weekday()]

        if show_lunar:
            left_line1 = lunar_info["lunar_short"]
            left_line2 = f"{wk_str} · {lunar_info['ganzhi_zodiac']}"
        else:
            left_line1 = f"{now_dt.year}年{now_dt.month}月{now_dt.day}日"
            left_line2 = f"{wk_str} · 点此切农历" if self.hover_date else wk_str

        # [基线 2: 主副标题行 y = 79 .. 97] 左侧日期
        p.setFont(self._font(8.8, QFont.Weight.DemiBold))
        p.setPen(c_sec)
        p.drawText(QRectF(px, 79.0, 160.0, 18.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, left_line1)

        # [基线 3: 次级辅助行 y = 97 .. 115] 左侧星期
        p.setFont(self._font(8.0))
        p.setPen(c_ter)
        p.drawText(QRectF(px, 97.0, 160.0, 18.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, left_line2)

        if not self.summary:
            p.setFont(self._font(8.8))
            p.setPen(c_ter)
            p.drawText(QRectF(w - px - 150.0, 50.0, 150.0, 36.0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "正在获取天气…")
            return

        ts = self.summary["temp_summary"]
        umb = self.summary["umbrella"]
        hourly_48: List[Dict[str, Any]] = self.summary.get("hourly_48") or self.summary["hourly_24"]
        tmr: Optional[Dict[str, Any]] = self.summary.get("tomorrow_detail")
        alerts: List[Dict[str, Any]] = self.summary["alerts"]
        days_5: List[Dict[str, Any]] = self.summary["forecast_days"]
        week_min = float(self.summary.get("week_t_min", -5))
        week_max = float(self.summary.get("week_t_max", 15))

        # [基线 1 右侧对称伙伴: 天气图标 + 大温度，严格右对齐于 w - px]
        temp_font = self._font(28.5, QFont.Weight.Normal)
        p.setFont(temp_font)
        p.setPen(c_white)
        t_str = f"{ts['temp']:.1f}°"
        t_w = QFontMetricsF(temp_font).horizontalAdvance(t_str)
        temp_x = w - px - t_w
        p.drawText(QRectF(temp_x, 32.0, t_w + 4.0, 45.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, t_str)

        draw_weather_icon(p, QRectF(temp_x - 42.0, 37.0, 36.0, 36.0), ts["icon_kind"], ts["is_day"])

        # [基线 2 右侧对称伙伴: 天气现象 · 高低温 · 体感，严格右对齐]
        right_line1 = f"{ts['weather_label']}  ·  {ts['today_min']}°~{ts['today_max']}°  ·  体感 {ts['feels_like']:.1f}°"
        p.setFont(self._font(8.8, QFont.Weight.DemiBold))
        p.setPen(c_sec)
        p.drawText(QRectF(px + 150.0, 79.0, inner_w - 150.0, 18.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, right_line1)

        # [基线 3 右侧对称伙伴: 昨日温差 · 穿衣提示，严格右对齐]
        right_line2 = f"{ts['diff_text']}  ·  {ts['wear_short']}"
        p.setFont(self._font(8.0))
        p.setPen(c_ter)
        p.drawText(QRectF(px + 150.0, 97.0, inner_w - 150.0, 18.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, right_line2)

        # 4. 极简【带伞提示栏】 (y = 123 .. 155, h = 32)
        umb_r = QRectF(px, 123.0, inner_w, 32.0)
        need_u = bool(umb["need_umbrella"])
        self._draw_module_box(p, umb_r, highlight_cyan=need_u)

        draw_minimal_umbrella(p, QRectF(px + 10.0, 129.0, 20.0, 20.0), active=need_u)

        p.setFont(self._font(9.0, QFont.Weight.DemiBold if need_u else QFont.Weight.Normal))
        p.setPen(c_white if need_u else c_sec)
        p.drawText(QRectF(px + 35.0, 123.0, inner_w - 46.0, 32.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, umb["title"])

        p.setFont(self._font(8.1, QFont.Weight.DemiBold if need_u else QFont.Weight.Normal))
        p.setPen(ACCENT_CYAN if (need_u or umb.get("has_tmr_warn")) else c_ter)
        p.drawText(QRectF(px + 10.0, 123.0, inner_w - 20.0, 32.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, umb["right_note"])

        # 5. 【24 小时视窗（光标自然滑过平滑延伸至 48 小时）】 (y = 163 .. 279, h = 116)
        h24_box = QRectF(px, 163.0, inner_w, 116.0)
        self._draw_module_box(p, h24_box)
        self.hourly_chart_rect = QRectF(px + 7.0, 188.0, inner_w - 14.0, 89.0)

        max_pan = max(0, len(hourly_48) - 24)
        pan_f = max(0.0, min(float(max_pan), self.hour_pan_offset))
        start_int = int(round(pan_f))

        # 右上角 48h 视窗位置微型指示器
        track_w = 38.0
        track_x = w - px - 11.0 - track_w

        if self.hover_global_idx is not None and 0 <= self.hover_global_idx < len(hourly_48):
            hd = hourly_48[self.hover_global_idx]
            mm_str = f" · {hd['mm']:.1f}mm" if hd["mm"] > 0 else ""
            p.setFont(self._font(8.1, QFont.Weight.DemiBold))
            p.setPen(c_white)
            p.drawText(
                QRectF(px + 11.0, 167.0, inner_w - 22.0, 18.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                f"{hd['day_prefix']}{hd['hour_str']}  {hd['weather_label']}  {hd['temp']:.1f}° (体感 {hd['feels_like']:.1f}°)",
            )
            p.setPen(ACCENT_CYAN if hd["prob"] >= 30 else c_ter)
            p.drawText(
                QRectF(px + 11.0, 167.0, track_x - px - 18.0, 18.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                f"降水 {hd['prob']}%{mm_str}",
            )
        else:
            p.setFont(self._font(8.0, QFont.Weight.DemiBold))
            p.setPen(c_ter)
            hdr_title = "24 小时预报" if start_int == 0 else f"未来 {start_int + 1}–{min(len(hourly_48), start_int + 24)} 小时"
            p.drawText(QRectF(px + 11.0, 167.0, 130.0, 18.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, hdr_title)

            p.setFont(self._font(7.5))
            p.setPen(c_dim)
            p.drawText(
                QRectF(px + 110.0, 167.0, track_x - px - 118.0, 18.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                "移入向右滑看 48 小时",
            )

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 22))
        p.drawRoundedRect(QRectF(track_x, 174.0, track_w, 4.0), 2.0, 2.0)
        thumb_w = track_w * 0.5
        thumb_ratio = (pan_f / max_pan) if max_pan > 0 else 0.0
        p.setBrush(QColor(255, 255, 255, 160 if self.cursor_chart_u is not None else 85))
        p.drawRoundedRect(QRectF(track_x + thumb_ratio * (track_w - thumb_w), 174.0, thumb_w, 4.0), 2.0, 2.0)

        p.setPen(QPen(c_div, 0.8))
        p.drawLine(QPointF(px + 10.0, 187.0), QPointF(w - px - 10.0, 187.0))

        # 亚像素级连续平滑绘制 24h 视窗（在 48h 全序列上裁剪渲染，丝滑无跳帧）
        if hourly_48:
            chart_x = self.hourly_chart_rect.left()
            chart_w = self.hourly_chart_rect.width()
            col_w = chart_w / 24.0
            all_t = [x["temp"] for x in hourly_48]
            t_lo, t_hi = min(all_t), max(all_t)
            t_span = max(1.5, t_hi - t_lo)

            y_top, y_bot = 225.0, 246.0
            all_pts: List[QPointF] = []
            for g_idx, item in enumerate(hourly_48):
                cx = chart_x + (g_idx - pan_f + 0.5) * col_w
                cy = y_bot - ((item["temp"] - t_lo) / t_span) * (y_bot - y_top)
                all_pts.append(QPointF(cx, cy))

            p.save()
            p.setClipRect(QRectF(px + 3.0, 188.0, inner_w - 6.0, 90.0))

            # (a) 逐小时降水微柱
            bar_base = 259.0
            g_first = max(0, int(pan_f) - 1)
            g_last = min(len(hourly_48), int(pan_f) + 26)
            for g_idx in range(g_first, g_last):
                item = hourly_48[g_idx]
                cx = all_pts[g_idx].x()
                prob = item["prob"]
                if prob >= 25 or item["is_wet"]:
                    bh = max(2.5, (prob / 100.0) * 10.5)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(100, 210, 255, 195 if item["is_wet"] else 105))
                    p.drawRoundedRect(QRectF(cx - 1.8, bar_base - bh, 3.6, bh), 1.6, 1.6)
                else:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(255, 255, 255, 18))
                    p.drawEllipse(QPointF(cx, bar_base - 1.0), 0.9, 0.9)

            # (b) 平滑连续温度曲线
            curve = QPainterPath()
            curve.moveTo(all_pts[g_first])
            for g_idx in range(g_first + 1, g_last):
                p0, p1 = all_pts[g_idx - 1], all_pts[g_idx]
                mx_c = (p0.x() + p1.x()) * 0.5
                curve.cubicTo(QPointF(mx_c, p0.y()), QPointF(mx_c, p1.y()), p1)

            fill = QPainterPath(curve)
            fill.lineTo(all_pts[g_last - 1].x(), 257.0)
            fill.lineTo(all_pts[g_first].x(), 257.0)
            fill.closeSubpath()
            fg = QLinearGradient(0, y_top, 0, 257.0)
            fg.setColorAt(0.0, QColor(255, 255, 255, 26))
            fg.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(fg))
            p.drawPath(fill)

            p.setPen(QPen(QColor(255, 255, 255, 212), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(curve)

            # (c) 每隔 3 小时绘制图标、温度与时间刻度
            for g_idx in range(g_first, g_last):
                if g_idx % 3 != 0:
                    continue
                item = hourly_48[g_idx]
                cx, cy = all_pts[g_idx].x(), all_pts[g_idx].y()
                if cx < chart_x + 3.0 or cx > chart_x + chart_w - 3.0:
                    continue

                draw_weather_icon(p, QRectF(cx - 7.0, 192.0, 14.0, 14.0), item["icon_kind"], item["is_day"])

                p.setFont(self._font(7.5, QFont.Weight.DemiBold if g_idx == 0 else QFont.Weight.Normal))
                p.setPen(c_white if g_idx == 0 else c_sec)
                p.drawText(QRectF(cx - 15.0, cy - 14.0, 30.0, 12.0), Qt.AlignmentFlag.AlignCenter, f"{round(item['temp'])}°")

                lbl_h = item["short_h"]
                p.setFont(self._font(7.3, QFont.Weight.DemiBold if lbl_h in ("现在", "明日", "后日") else QFont.Weight.Normal))
                p.setPen(c_sec if lbl_h in ("现在", "明日", "后日") else c_ter)
                p.drawText(QRectF(cx - 20.0, 260.0, 40.0, 14.0), Qt.AlignmentFlag.AlignCenter, lbl_h)

            if all_pts[0].x() >= chart_x:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c_white)
                p.drawEllipse(all_pts[0], 2.6, 2.6)

            if self.hover_global_idx is not None and 0 <= self.hover_global_idx < len(all_pts):
                hp = all_pts[self.hover_global_idx]
                p.setPen(QPen(QColor(255, 255, 255, 100), 0.9, Qt.PenStyle.DashLine))
                p.drawLine(QPointF(hp.x(), 191.0), QPointF(hp.x(), 260.0))
                p.setPen(QPen(QColor(24, 24, 26), 1.4))
                p.setBrush(c_white)
                p.drawEllipse(hp, 3.8, 3.8)

            p.restore()

        # 6. 【明天的天气详情模块】 (y = 287 .. 379, h = 92)
        tmr_box = QRectF(px, 287.0, inner_w, 92.0)
        self._draw_module_box(p, tmr_box)

        if tmr:
            p.setFont(self._font(8.3, QFont.Weight.DemiBold))
            p.setPen(c_white)
            t_head = f"{tmr['title']}"
            th_w = QFontMetricsF(p.font()).horizontalAdvance(t_head)
            p.drawText(QRectF(px + 11.0, 291.0, th_w + 4.0, 20.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, t_head)

            draw_weather_icon(p, QRectF(px + 15.0 + th_w, 293.0, 15.0, 15.0), tmr["icon_kind"], True)

            p.setFont(self._font(8.0))
            p.setPen(c_sec)
            diff_seg = f" · {tmr['diff_txt']}" if tmr.get("diff_txt") else ""
            mid_info = f"{tmr['weather_label']} {tmr['t_min']}°~{tmr['t_max']}°{diff_seg}"
            mid_x = px + 34.0 + th_w
            mid_w = QFontMetricsF(p.font()).horizontalAdvance(mid_info)
            p.drawText(QRectF(mid_x, 291.0, mid_w + 6.0, 20.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, mid_info)

            right_avail = max(60.0, (w - px - 11.0) - (mid_x + mid_w + 10.0))
            p.setFont(self._font(7.9, QFont.Weight.DemiBold if tmr["need_umbrella"] else QFont.Weight.Normal))
            p.setPen(ACCENT_CYAN if tmr["need_umbrella"] else c_ter)
            tip_elided = QFontMetricsF(p.font()).elidedText(tmr["rain_tip"], Qt.TextElideMode.ElideLeft, right_avail)
            p.drawText(QRectF(w - px - 11.0 - right_avail, 291.0, right_avail, 20.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, tip_elided)

            p.setPen(QPen(c_div, 0.8))
            p.drawLine(QPointF(px + 10.0, 314.0), QPointF(w - px - 10.0, 314.0))

            periods = tmr.get("periods", [])
            if periods:
                pw_col = (inner_w - 16.0) / len(periods)
                for idx, pd in enumerate(periods):
                    cx0 = px + 8.0 + idx * pw_col
                    if idx > 0:
                        p.setPen(QPen(QColor(255, 255, 255, 12), 0.8))
                        p.drawLine(QPointF(cx0, 320.0), QPointF(cx0, 372.0))

                    p.setFont(self._font(7.4))
                    p.setPen(c_ter)
                    p.drawText(QRectF(cx0, 318.0, pw_col, 14.0), Qt.AlignmentFlag.AlignCenter, f"{pd['name']} {pd['hour']}")

                    if pd["prob"] >= 35:
                        draw_weather_icon(p, QRectF(cx0 + pw_col * 0.5 - 19.0, 335.0, 15.0, 15.0), pd["icon_kind"], pd["is_day"])
                        p.setFont(self._font(7.3, QFont.Weight.DemiBold))
                        p.setPen(ACCENT_CYAN)
                        p.drawText(QRectF(cx0 + pw_col * 0.5 - 2.0, 335.0, 28.0, 15.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, f"{pd['prob']}%")
                    else:
                        draw_weather_icon(p, QRectF(cx0 + (pw_col - 15.0) * 0.5, 335.0, 15.0, 15.0), pd["icon_kind"], pd["is_day"])

                    p.setFont(self._font(7.8, QFont.Weight.DemiBold))
                    p.setPen(c_sec)
                    p.drawText(QRectF(cx0, 355.0, pw_col, 16.0), Qt.AlignmentFlag.AlignCenter, f"{pd['weather_label']} {pd['temp']}°")

        # 7. 极简横向多日趋势 + 恶劣天气摘要 (y = 387 .. 536, h = 149)
        days_box = QRectF(px, 387.0, inner_w, 149.0)
        self._draw_module_box(p, days_box)
        self.advisory_rect = QRectF(px + 8.0, 390.0, inner_w - 16.0, 22.0)

        if alerts:
            self.advisory_tip = "\n".join(f"• {a['tag']}：{a['detail']}" for a in alerts)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ACCENT_SUN)
            p.drawEllipse(QPointF(px + 14.5, 401.0), 2.5, 2.5)

            adv_str = " · ".join(a["tag"] for a in alerts[:4])
            p.setFont(self._font(8.0, QFont.Weight.DemiBold))
            elided = QFontMetricsF(p.font()).elidedText(f"近期留意：{adv_str}", Qt.TextElideMode.ElideRight, inner_w - 32.0)
            p.setPen(c_sec)
            p.drawText(QRectF(px + 22.0, 391.0, inner_w - 32.0, 20.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
        else:
            self.advisory_tip = ""
            p.setFont(self._font(8.0))
            p.setPen(c_ter)
            p.drawText(QRectF(px + 11.0, 391.0, inner_w - 22.0, 20.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "近期趋势  ·  未来 7 天无严寒或强降雨等恶劣天气")

        p.setPen(QPen(c_div, 0.8))
        p.drawLine(QPointF(px + 10.0, 414.0), QPointF(w - px - 10.0, 414.0))

        self.day_hit_rects.clear()
        if days_5:
            cold_th = float(self.cfg.get("cold_threshold_c", 2.0))
            t_range_span = max(2.0, week_max - week_min)
            row_h = 22.8
            base_ry = 418.0

            for i, d in enumerate(days_5[:5]):
                ry = base_ry + i * row_h
                row_r = QRectF(px + 8.0, ry, inner_w - 16.0, row_h)
                tip = (
                    f"{d['day_name']} ({d['short_date']})：{d['weather_label']}  {d['t_min']}° ~ {d['t_max']}°C\n"
                    f"降水概率 {d['precip_prob']}%（预计 {d['precip_mm']}mm）"
                )
                self.day_hit_rects.append((row_r, tip))

                if i > 0:
                    p.setPen(QPen(QColor(255, 255, 255, 10), 0.7))
                    p.drawLine(QPointF(px + 11.0, ry), QPointF(w - px - 11.0, ry))

                p.setFont(self._font(8.3, QFont.Weight.DemiBold))
                p.setPen(c_sec)
                p.drawText(QRectF(px + 11.0, ry, 38.0, row_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, d["day_name"])

                p.setFont(self._font(7.4))
                p.setPen(c_dim)
                p.drawText(QRectF(px + 50.0, ry, 34.0, row_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, d["short_date"])

                draw_weather_icon(p, QRectF(px + 90.0, ry + 3.4, 16.0, 16.0), d["icon_kind"], True)
                if d["precip_prob"] >= 35:
                    p.setFont(self._font(7.3, QFont.Weight.DemiBold))
                    p.setPen(ACCENT_CYAN)
                    p.drawText(QRectF(px + 108.0, ry, 32.0, row_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, f"{d['precip_prob']}%")

                cond_txt = d["weather_label"]
                if d["t_min"] <= cold_th and "雪" not in cond_txt:
                    cond_txt = f"{cond_txt}·严寒"
                p.setFont(self._font(7.8, QFont.Weight.DemiBold if d["alert_level"] == "high" else QFont.Weight.Normal))
                p.setPen(c_white if d["alert_level"] == "high" else c_ter)
                p.drawText(QRectF(px + 144.0, ry, 60.0, row_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, cond_txt)

                p.setFont(self._font(8.0))
                p.setPen(c_ter)
                p.drawText(QRectF(px + 204.0, ry, 34.0, row_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{d['t_min']}°")

                track_rx = px + 244.0
                track_rw = 92.0
                track_ry = ry + (row_h - 4.0) * 0.5
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 24))
                p.drawRoundedRect(QRectF(track_rx, track_ry, track_rw, 4.0), 2.0, 2.0)

                f0 = max(0.0, min(1.0, (d["t_min"] - week_min) / t_range_span))
                f1 = max(f0 + 0.08, min(1.0, (d["t_max"] - week_min) / t_range_span))
                bx0 = track_rx + f0 * track_rw
                bw_bar = max(6.0, (f1 - f0) * track_rw)

                bar_grad = QLinearGradient(bx0, 0, bx0 + bw_bar, 0)
                if d["t_min"] <= cold_th:
                    bar_grad.setColorAt(0.0, ACCENT_CYAN)
                    bar_grad.setColorAt(1.0, QColor(255, 255, 255, 195))
                else:
                    bar_grad.setColorAt(0.0, QColor(255, 255, 255, 115))
                    bar_grad.setColorAt(1.0, QColor(255, 255, 255, 215))
                p.setBrush(QBrush(bar_grad))
                p.drawRoundedRect(QRectF(bx0, track_ry, bw_bar, 4.0), 2.0, 2.0)

                p.setFont(self._font(8.1, QFont.Weight.DemiBold))
                p.setPen(c_white)
                p.drawText(QRectF(track_rx + track_rw + 6.0, ry, 28.0, row_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, f"{d['t_max']}°")

        # 8. 前景动态粒子层（细微前景雨滴/雪花 + 最底部无遮挡地面雨滴溅射水花与扩散涟漪）与卡片描边
        if fx_on:
            p.save()
            p.setClipPath(card_path)
            self.scene_fx.render_foreground(p)
            p.restore()

        rim_col = QColor(255, 255, 255, 32)
        if fx_on and self.scene_fx.kind == "sun" and self.scene_fx.is_day:
            rim_col = QColor(255, 224, 130, 56)
        elif fx_on and self.scene_fx.kind in ("rain", "heavy_rain", "thunder", "snow"):
            rim_col = QColor(145, 222, 255, 48)
        p.setPen(QPen(rim_col, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(card_path)

    # --------------------------------------------------------------------------
    # 鼠标移动（光标自然跟随浏览 48 小时，无需点击抓取）、点击与桌面拖拽
    # --------------------------------------------------------------------------
    def _max_pan_hours(self) -> int:
        if not self.summary:
            return 0
        h48 = self.summary.get("hourly_48") or []
        return max(0, len(h48) - 24)

    def mouseMoveEvent(self, event) -> None:
        pt = event.position()

        # 1. 拖动挂件窗口（仅当在空白处按下且未锁定桌面位置时）
        if self.drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton) and not self.cfg.get("locked", False):
            self.move(event.globalPosition().toPoint() - self.drag_offset)
            keep_at_desktop_bottom(int(self.winId()))
            event.accept()
            return

        need_repaint = False

        # 2. 顶部按钮与日期热区悬停
        new_btn = None
        for k, r in self.btn_rects.items():
            if r.contains(pt):
                new_btn = k
                break
        if new_btn != self.hover_btn:
            self.hover_btn = new_btn
            need_repaint = True

        new_hov_date = self.date_hit_rect.contains(pt)
        if new_hov_date != self.hover_date:
            self.hover_date = new_hov_date
            need_repaint = True

        # 3. 24->48 小时图表区：跟随光标自然平滑移动（左端=0..24h，右端平滑延伸至24..48h）
        if self.summary and self.hourly_chart_rect.contains(pt):
            h48 = self.summary.get("hourly_48") or []
            if h48:
                u = (pt.x() - self.hourly_chart_rect.left()) / max(1.0, self.hourly_chart_rect.width())
                u = max(0.0, min(1.0, u))
                self.cursor_chart_u = u

                # 两端留 6% 舒适缓冲带：最左稳看“现在”，向右滑自然平滑推进至第 48 小时
                u_pan = max(0.0, min(1.0, (u - 0.06) / 0.88))
                max_pan = float(self._max_pan_hours())
                self._set_target_pan(u_pan * max_pan)

                g_idx = int(round(self.hour_pan_offset + u * 23.0))
                new_g = max(0, min(len(h48) - 1, g_idx))
                if new_g != self.hover_global_idx:
                    self.hover_global_idx = new_g
                    need_repaint = True
        else:
            if self.cursor_chart_u is not None or self.hover_global_idx is not None:
                self.cursor_chart_u = None
                self.hover_global_idx = None
                self._set_target_pan(0.0)
                need_repaint = True

        self.setCursor(Qt.CursorShape.PointingHandCursor if (new_btn or new_hov_date) else Qt.CursorShape.ArrowCursor)

        # 4. 辅助详情气泡
        if new_btn == "pin":
            pin_tip = "已固定在桌面（解锁后可移动；始终位于所有应用下方）" if self.cfg.get("locked") else "点击固定在桌面当前位置（始终位于所有应用下方）"
            QToolTip.showText(event.globalPosition().toPoint(), pin_tip, self)
        elif self.advisory_tip and self.advisory_rect.contains(pt):
            QToolTip.showText(event.globalPosition().toPoint(), self.advisory_tip, self)
        else:
            for r, detail in self.day_hit_rects:
                if r.contains(pt):
                    QToolTip.showText(event.globalPosition().toPoint(), detail, self)
                    break

        if need_repaint:
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        changed = False
        if self.hover_btn is not None or self.hover_date:
            self.hover_btn = None
            self.hover_date = False
            changed = True
        if self.cursor_chart_u is not None or self.hover_global_idx is not None:
            self.cursor_chart_u = None
            self.hover_global_idx = None
            self._set_target_pan(0.0)
            changed = True
        self.setCursor(Qt.CursorShape.ArrowCursor)
        if changed:
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pt = event.position()

            # 1. 顶部按钮点击（设置使用 QTimer 异步弹出非模态窗口，彻底杜绝阻塞卡死）
            for k, r in self.btn_rects.items():
                if r.contains(pt):
                    if k in ("city", "settings"):
                        QTimer.singleShot(0, self.open_settings)
                    elif k == "refresh":
                        self.refresh_weather(relocate=False)
                    elif k == "pin":
                        self.toggle_lock()
                    keep_at_desktop_bottom(int(self.winId()))
                    event.accept()
                    return

            # 2. 点击日期 -> 切换 公历 ↔ 农历
            if self.date_hit_rect.contains(pt):
                self.cfg["show_lunar"] = not bool(self.cfg.get("show_lunar", False))
                we.save_config(self.cfg)
                self.update()
                keep_at_desktop_bottom(int(self.winId()))
                event.accept()
                return

            # 3. 拖拽移动桌面挂件（若不在图表区且未锁定桌面位置）
            if not self.cfg.get("locked", False) and not self.hourly_chart_rect.contains(pt):
                self.drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                keep_at_desktop_bottom(int(self.winId()))
                event.accept()
                return

        keep_at_desktop_bottom(int(self.winId()))
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.drag_offset is not None:
            self.drag_offset = None
            self.cfg["pos_x"] = int(self.x())
            self.cfg["pos_y"] = int(self.y())
            we.save_config(self.cfg)
            keep_at_desktop_bottom(int(self.winId()))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    # --------------------------------------------------------------------------
    # 系统托盘与非模态设置管理
    # --------------------------------------------------------------------------
    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self)
        self.tray.setIcon(create_tray_icon(False, "no_rain", None))
        self.tray.setToolTip("极简桌面时钟天气小工具")

        self.tray_menu = QMenu()
        self.tray_menu.setStyleSheet(
            """
            QMenu {
                background-color: #1C1C1E; color: #F5F5F7; border: 1px solid #38383A;
                border-radius: 9px; padding: 4px; font-family: 'Microsoft YaHei'; font-size: 12px;
            }
            QMenu::item { padding: 5px 18px; border-radius: 5px; }
            QMenu::item:selected { background-color: #0A84FF; color: #FFFFFF; }
            QMenu::separator { height: 1px; background: #2C2C2E; margin: 4px 6px; }
            """
        )

        self.act_lock = QAction("固定在桌面 (锁定位置)", self.tray_menu)
        self.act_lock.setCheckable(True)
        self.act_lock.triggered.connect(self.toggle_lock)
        self.tray_menu.addAction(self.act_lock)

        self.act_ct = QAction("鼠标点击穿透", self.tray_menu)
        self.act_ct.setCheckable(True)
        self.act_ct.triggered.connect(self.toggle_click_through)
        self.tray_menu.addAction(self.act_ct)

        self.act_lunar = QAction("显示农历日期", self.tray_menu)
        self.act_lunar.setCheckable(True)
        self.act_lunar.triggered.connect(self.toggle_lunar)
        self.tray_menu.addAction(self.act_lunar)

        self.act_auto = QAction("开机自动启动", self.tray_menu)
        self.act_auto.setCheckable(True)
        self.act_auto.triggered.connect(self.toggle_autostart)
        self.tray_menu.addAction(self.act_auto)

        self.tray_menu.addSeparator()

        self.act_fx_toggle = QAction("开启全卡片动态天气特效", self.tray_menu)
        self.act_fx_toggle.setCheckable(True)
        self.act_fx_toggle.triggered.connect(self.toggle_dynamic_fx)
        self.tray_menu.addAction(self.act_fx_toggle)

        self.fx_submenu = self.tray_menu.addMenu("动态天气场景预览")
        self.fx_submenu.setStyleSheet(self.tray_menu.styleSheet())
        self.fx_scene_actions: Dict[str, QAction] = {}
        for sc_key, sc_title in WeatherSceneFX.SCENE_PRESETS:
            act_sc = QAction(sc_title, self.fx_submenu)
            act_sc.setCheckable(True)
            act_sc.triggered.connect(lambda _chk=False, k=sc_key: self.set_fx_preview_scene(k))
            self.fx_submenu.addAction(act_sc)
            self.fx_scene_actions[sc_key] = act_sc

        act_ref = QAction("立即刷新天气", self.tray_menu)
        act_ref.triggered.connect(lambda: self.refresh_weather(relocate=False))
        self.tray_menu.addAction(act_ref)

        act_set = QAction("城市与预警设置…", self.tray_menu)
        act_set.triggered.connect(lambda: QTimer.singleShot(0, self.open_settings))
        self.tray_menu.addAction(act_set)

        self.tray_menu.addSeparator()

        act_quit = QAction("退出", self.tray_menu)
        act_quit.triggered.connect(QApplication.instance().quit)
        self.tray_menu.addAction(act_quit)

        self.tray_menu.aboutToShow.connect(self._sync_menu_actions)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _sync_menu_actions(self) -> None:
        ct = bool(self.cfg.get("click_through", False))
        self.act_ct.setChecked(ct)
        self.act_ct.setText("鼠标点击穿透（已开启，点击关闭）" if ct else "鼠标点击穿透")
        self.act_lock.setChecked(bool(self.cfg.get("locked", False)))
        self.act_lunar.setChecked(bool(self.cfg.get("show_lunar", False)))
        self.act_auto.setChecked(we.is_autostart_enabled())
        self.act_fx_toggle.setChecked(bool(self.cfg.get("dynamic_fx", True)))
        for sc_key, act_sc in self.fx_scene_actions.items():
            act_sc.setChecked(self.fx_preview_mode == sc_key)

    def contextMenuEvent(self, event) -> None:
        self._sync_menu_actions()
        self.tray_menu.exec(event.globalPos())
        keep_at_desktop_bottom(int(self.winId()))

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            if self.cfg.get("click_through", False):
                self.cfg["click_through"] = False
                we.save_config(self.cfg)
                QTimer.singleShot(15, lambda: self._apply_window_state(initial=False))
                self.tray.showMessage(
                    "已关闭鼠标穿透",
                    "桌面挂件已恢复点击与悬停交互。",
                    QSystemTrayIcon.MessageIcon.Information,
                    2200,
                )
                return
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.showNormal()
            keep_at_desktop_bottom(int(self.winId()))

    def toggle_lock(self) -> None:
        self.cfg["locked"] = not bool(self.cfg.get("locked", False))
        we.save_config(self.cfg)
        self.update()
        keep_at_desktop_bottom(int(self.winId()))

    def toggle_lunar(self) -> None:
        self.cfg["show_lunar"] = not bool(self.cfg.get("show_lunar", False))
        we.save_config(self.cfg)
        self.update()

    def toggle_autostart(self) -> None:
        we.set_autostart_enabled(not we.is_autostart_enabled())

    def toggle_click_through(self) -> None:
        new_val = not bool(self.cfg.get("click_through", False))
        self.cfg["click_through"] = new_val
        we.save_config(self.cfg)
        QTimer.singleShot(20, lambda: self._finish_click_through_toggle(new_val))

    def _finish_click_through_toggle(self, enabled: bool) -> None:
        self._apply_window_state(initial=False)
        if self.raw_data:
            self._rebuild_summary(self.raw_data, allow_notify=False)
        if enabled:
            self.tray.showMessage(
                "已开启鼠标穿透",
                "右键托盘图标取消勾选，或直接双击托盘天气图标即可恢复交互。",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )

    def toggle_dynamic_fx(self) -> None:
        self.cfg["dynamic_fx"] = not bool(self.cfg.get("dynamic_fx", True))
        we.save_config(self.cfg)
        self._update_fx_timer_state()
        self.update()

    def set_fx_preview_scene(self, scene_key: str) -> None:
        self.fx_preview_mode = scene_key
        if not self.cfg.get("dynamic_fx", True):
            self.cfg["dynamic_fx"] = True
            we.save_config(self.cfg)
            self._update_fx_timer_state()
        if self.raw_data:
            self._rebuild_summary(self.raw_data, allow_notify=False)
        else:
            if scene_key == "sun_day":
                self.scene_fx.set_scene("sun", True)
            elif scene_key == "sun_night":
                self.scene_fx.set_scene("sun", False)
            elif scene_key != "auto":
                self.scene_fx.set_scene(scene_key, True)
            self.update()

    def open_settings(self) -> None:
        """非模态置顶打开设置面板，挂件旁就近弹出，绝不卡死主界面或被其他窗口遮挡"""
        if self.settings_dlg is not None:
            try:
                if self.settings_dlg.isVisible():
                    self.settings_dlg.showNormal()
                    self.settings_dlg.raise_()
                    self.settings_dlg.activateWindow()
                    bring_dialog_to_topmost(int(self.settings_dlg.winId()))
                    return
            except RuntimeError:
                self.settings_dlg = None

        dlg = SettingsDialog(self.cfg)
        dlg.settings_saved.connect(self._on_settings_saved)
        dlg.destroyed.connect(self._on_settings_closed)

        # 紧贴挂件左侧或屏幕中央弹出
        screen = QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            tx = self.x() - dlg.width() - 14
            if tx < avail.left() + 10:
                tx = min(avail.right() - dlg.width() - 10, self.x() + self.width() + 14)
            ty = max(avail.top() + 20, min(self.y(), avail.bottom() - 480))
            dlg.move(tx, ty)

        self.settings_dlg = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        bring_dialog_to_topmost(int(dlg.winId()))

    def _on_settings_saved(self, new_cfg: Dict[str, Any]) -> None:
        old_city = (self.cfg.get("city_name"), self.cfg.get("latitude"), self.cfg.get("longitude"))
        self.cfg = new_cfg
        self.cfg["always_on_top"] = False
        we.save_config(self.cfg)
        new_city = (self.cfg.get("city_name"), self.cfg.get("latitude"), self.cfg.get("longitude"))
        if new_city != old_city or self.raw_data is None:
            self.refresh_weather(relocate=False)
        else:
            self._rebuild_summary(self.raw_data, allow_notify=False)
        keep_at_desktop_bottom(int(self.winId()))

    def _on_settings_closed(self) -> None:
        self.settings_dlg = None
        keep_at_desktop_bottom(int(self.winId()))
        QTimer.singleShot(200, trim_process_memory)

    def _capture_and_exit(self) -> None:
        if not self.screenshot_path:
            return
        try:
            # 预推进物理粒子帧，使雨滴已充分落至底部激起水花涟漪、雪花散布全屏进入消融区间
            for _ in range(95):
                self.scene_fx.step(0.033)
            if self.scene_fx.kind == "thunder":
                self.scene_fx._spawn_lightning()
            self.repaint()

            out = Path(self.screenshot_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            canvas = QPixmap(self.width() + 32, self.height() + 32)
            canvas.fill(QColor("#2A2D34"))
            p = QPainter(canvas)
            bg_grad = QLinearGradient(0, 0, canvas.width(), canvas.height())
            bg_grad.setColorAt(0.0, QColor("#323640"))
            bg_grad.setColorAt(1.0, QColor("#1D2026"))
            p.fillRect(canvas.rect(), bg_grad)
            p.drawPixmap(16, 16, self.grab())
            p.end()
            canvas.save(str(out), "PNG")
        finally:
            QApplication.instance().quit()


def _detach_windows_console() -> None:
    """
    彻底脱离 Windows 控制台窗口（兼容 uv venv 下 pythonw.exe 拉起 python.exe 子进程产生黑框的情况）。
    脱离后黑框立即自动销毁，且关闭任何 CMD/终端窗口均不会终止桌面挂件进程。
    """
    if sys.platform != "win32":
        return
    try:
        hwnd_con = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd_con:
            ctypes.windll.user32.ShowWindow(hwnd_con, 0)  # SW_HIDE 先瞬时隐藏，消除闪烁
            ctypes.windll.kernel32.FreeConsole()
        devnull_out = open(os.devnull, "w", encoding="utf-8", errors="ignore")
        devnull_in = open(os.devnull, "r", encoding="utf-8", errors="ignore")
        sys.stdout = devnull_out
        sys.stderr = devnull_out
        sys.stdin = devnull_in
    except Exception:
        pass


_SINGLE_INSTANCE_MUTEX = None


def _acquire_single_instance() -> bool:
    """防止重复双击启动多个重叠挂件实例"""
    global _SINGLE_INSTANCE_MUTEX
    if sys.platform != "win32":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, "Local\\MinimalWeatherAlertWidget_SingleInstance")
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return False
        _SINGLE_INSTANCE_MUTEX = handle
        return True
    except Exception:
        return True


def main() -> None:
    if "--help" not in sys.argv and "-h" not in sys.argv and "--screenshot" not in sys.argv:
        _detach_windows_console()
        if not _acquire_single_instance():
            sys.exit(0)

    parser = argparse.ArgumentParser(description="极简桌面时钟天气小工具")
    parser.add_argument("--demo-rain", action="store_true", help="预览降雨带伞模式")
    parser.add_argument("--fx-scene", type=str, default=None, help="预览指定动态天气场景(sun_day/rain/heavy_rain/snow/thunder/fog/cloudy/sun_night)")
    parser.add_argument("--hover-global", type=int, default=None, help="截图时模拟悬停第N全局小时(0..47)")
    parser.add_argument("--pan-hour", type=float, default=0.0, help="截图时模拟向后平移N小时(0..24)")
    parser.add_argument("--lunar", action="store_true", help="截图时显示农历日期")
    parser.add_argument("--screenshot", type=str, default=None, help="渲染完成后保存截图并退出")
    args = parser.parse_args()

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    f = QFont("Microsoft YaHei", 9)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(f)

    widget = MinimalWeatherWidget(
        demo_rain=args.demo_rain,
        screenshot_path=args.screenshot,
        initial_pan_h=args.pan_hour,
        force_lunar=True if args.lunar else None,
        fx_override=args.fx_scene,
    )
    if args.hover_global is not None:
        widget.hover_global_idx = max(0, min(47, args.hover_global))
        widget.cursor_chart_u = 0.75
    app.aboutToQuit.connect(lambda: widget.worker.wait(1500) if (widget.worker and widget.worker.isRunning()) else None)
    widget.show()
    QTimer.singleShot(600, trim_process_memory)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
