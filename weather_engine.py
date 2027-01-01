# -*- coding: utf-8 -*-
"""
极简低内存版 · 桌面天气与预警核心引擎 (纯 Python 标准库实现，零第三方 HTTP 依赖，纯 D 盘存储)
功能：
1. 国内精准 IP 定位（标准库直连绕过代理误判）+ 中文城市搜索
2. Open-Meteo 免 Key 实时 + 未来 24 小时逐小时精细预报 + 昨日同期温差 + 未来 7 天恶劣天气雷达
3. Windows 注册表当前用户开机自启开关（零 C 盘文件写入）
"""

from __future__ import annotations

import json
import ssl
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

IS_FROZEN = bool(getattr(sys, "frozen", False))
BASE_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

CONFIG_PATH = DATA_DIR / "config.json"
CACHE_PATH = DATA_DIR / "weather_cache.json"
VBS_LAUNCHER_PATH = BASE_DIR / "启动天气小工具.vbs"

STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APP_NAME = "MinimalWeatherAlertWidget"

DEFAULT_CONFIG: Dict[str, Any] = {
    "auto_locate": True,
    "city_name": "武汉",
    "admin1": "湖北",
    "latitude": 30.5833,
    "longitude": 114.2667,
    "cold_threshold_c": 2.0,
    "temp_drop_threshold_c": 5.0,
    "wind_warn_kmh": 38.0,
    "heat_threshold_c": 35.0,
    "refresh_minutes": 15,
    "opacity": 0.88,
    "always_on_top": False,
    "locked": False,
    "show_lunar": False,
    "dynamic_fx": True,
    "click_through": False,
    "desktop_notify": True,
    "pos_x": None,
    "pos_y": None,
}

BUILTIN_CN_CITIES: Dict[str, Tuple[str, float, float]] = {
    "武汉": ("湖北", 30.5833, 114.2667),
    "北京": ("北京", 39.9042, 116.4074),
    "上海": ("上海", 31.2304, 121.4737),
    "广州": ("广东", 23.1291, 113.2644),
    "深圳": ("广东", 22.5431, 114.0579),
    "杭州": ("浙江", 30.2741, 120.1551),
    "南京": ("江苏", 32.0603, 118.7969),
    "成都": ("四川", 30.5728, 104.0668),
    "重庆": ("重庆", 29.5630, 106.5516),
    "西安": ("陕西", 34.3416, 108.9398),
    "长沙": ("湖南", 28.2282, 112.9388),
    "合肥": ("安徽", 31.8206, 117.2272),
    "郑州": ("河南", 34.7466, 113.6253),
    "南昌": ("江西", 28.6820, 115.8579),
    "苏州": ("江苏", 31.2989, 120.5853),
    "天津": ("天津", 39.0842, 117.2009),
    "青岛": ("山东", 36.0671, 120.3826),
    "济南": ("山东", 36.6512, 117.1201),
    "厦门": ("福建", 24.4798, 118.0894),
    "福州": ("福建", 26.0745, 119.2965),
    "宁波": ("浙江", 29.8683, 121.5440),
    "无锡": ("江苏", 31.4912, 120.3119),
    "东莞": ("广东", 23.0207, 113.7518),
    "佛山": ("广东", 23.0215, 113.1214),
    "珠海": ("广东", 22.2710, 113.5767),
    "昆明": ("云南", 25.0389, 102.7183),
    "贵阳": ("贵州", 26.6470, 106.6302),
    "南宁": ("广西", 22.8170, 108.3665),
    "海口": ("海南", 20.0440, 110.1999),
    "三亚": ("海南", 18.2528, 109.5119),
    "哈尔滨": ("黑龙江", 45.8038, 126.5349),
    "长春": ("吉林", 43.8171, 125.3235),
    "沈阳": ("辽宁", 41.8057, 123.4315),
    "大连": ("辽宁", 38.9140, 121.6147),
    "石家庄": ("河北", 38.0428, 114.5149),
    "太原": ("山西", 37.8706, 112.5489),
    "呼和浩特": ("内蒙古", 40.8426, 111.7492),
    "兰州": ("甘肃", 36.0611, 103.8343),
    "西宁": ("青海", 36.6171, 101.7782),
    "银川": ("宁夏", 38.4872, 106.2309),
    "乌鲁木齐": ("新疆", 43.8256, 87.6168),
    "拉萨": ("西藏", 29.6525, 91.1721),
    "宜昌": ("湖北", 30.6920, 111.2865),
    "襄阳": ("湖北", 32.0090, 112.1224),
    "荆州": ("湖北", 30.3352, 112.2397),
    "黄冈": ("湖北", 30.4539, 114.8723),
}

WMO_MAP: Dict[int, Tuple[str, str, bool, bool, int]] = {
    0: ("晴", "sun", False, False, 0),
    1: ("少云", "partly_cloudy", False, False, 0),
    2: ("多云", "partly_cloudy", False, False, 0),
    3: ("阴", "cloudy", False, False, 0),
    45: ("雾", "fog", False, False, 1),
    48: ("浓雾", "fog", False, False, 2),
    51: ("毛毛雨", "drizzle", True, False, 1),
    53: ("毛毛雨", "drizzle", True, False, 1),
    55: ("细雨", "rain", True, False, 1),
    56: ("冻细雨", "rain", True, False, 2),
    57: ("强冻雨", "heavy_rain", True, False, 3),
    61: ("小雨", "rain", True, False, 1),
    63: ("中雨", "rain", True, False, 2),
    65: ("大雨", "heavy_rain", True, False, 3),
    66: ("冻雨", "heavy_rain", True, False, 3),
    67: ("强冻雨", "heavy_rain", True, False, 3),
    71: ("小雪", "snow", False, True, 2),
    73: ("中雪", "snow", False, True, 2),
    75: ("大雪", "snow", False, True, 3),
    77: ("雪粒", "snow", False, True, 2),
    80: ("阵雨", "rain", True, False, 1),
    81: ("中阵雨", "rain", True, False, 2),
    82: ("强阵雨", "heavy_rain", True, False, 3),
    85: ("阵雪", "snow", False, True, 2),
    86: ("强阵雪", "snow", False, True, 3),
    95: ("雷阵雨", "thunder", True, False, 3),
    96: ("雷暴冰雹", "thunder", True, False, 3),
    99: ("强雷暴", "thunder", True, False, 3),
}

WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
_SSL_CTX = ssl.create_default_context()


# ==============================================================================
# Windows 开机自启管理 (HKCU\...\Run，免管理员权限、零 C 盘文件写入)
# ==============================================================================
def is_autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, STARTUP_APP_NAME)
            return bool(val)
    except Exception:
        return False


def set_autostart_enabled(enabled: bool) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if IS_FROZEN:
                    cmd = f'"{Path(sys.executable).resolve()}"'
                else:
                    cmd = f'wscript.exe "{VBS_LAUNCHER_PATH}"'
                winreg.SetValueEx(key, STARTUP_APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, STARTUP_APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


# ==============================================================================
# 轻量级 HTTP 请求工具 (使用系统原生 SSL 与代理，比 requests 省 ~12MB 内存)
# ==============================================================================
def _http_get_bytes(url: str, timeout: float = 8.0, bypass_proxy: bool = False) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 MinimalWeatherWidget/2.0"})
    if bypass_proxy:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=_SSL_CTX),
        )
        with opener.open(req, timeout=timeout) as resp:
            return resp.read()
    else:
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
            return resp.read()


def get_wmo_info(code: Optional[int]) -> Tuple[str, str, bool, bool, int]:
    if code is None:
        return ("多云", "cloudy", False, False, 0)
    return WMO_MAP.get(int(code), ("多云", "cloudy", False, False, 0))


def kmh_to_wind_level(kmh: float) -> Tuple[int, str]:
    thresholds = [
        (1, 0, "无风"),
        (6, 1, "1级风"),
        (12, 2, "2级风"),
        (20, 3, "3级风"),
        (29, 4, "4级风"),
        (39, 5, "5级风"),
        (50, 6, "6级大风"),
        (62, 7, "7级疾风"),
        (75, 8, "8级大风"),
        (89, 9, "9级烈风"),
    ]
    for limit, level, desc in thresholds:
        if kmh < limit:
            return level, desc
    return 10, "10级以上狂风"


def load_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = CONFIG_PATH.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(CONFIG_PATH)


def load_cached_weather() -> Optional[Dict[str, Any]]:
    if CACHE_PATH.exists():
        try:
            return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def save_cached_weather(payload: Dict[str, Any]) -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp_path = CACHE_PATH.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(CACHE_PATH)
    except Exception:
        pass


def _clean_cn_city(raw: str) -> str:
    name = (raw or "").strip()
    for suffix in ("省", "市", "壮族自治区", "回族自治区", "维吾尔自治区", "自治区", "地区", "自治州", "盟", "特别行政区"):
        if len(name) > 2 and name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name


def search_cities(keyword: str) -> List[Dict[str, Any]]:
    kw = (keyword or "").strip()
    if not kw:
        return []

    results: List[Dict[str, Any]] = []
    seen = set()

    kw_clean = _clean_cn_city(kw)
    for cname, (prov, lat, lon) in BUILTIN_CN_CITIES.items():
        if kw_clean in cname or cname in kw_clean:
            key = (round(lat, 2), round(lon, 2))
            seen.add(key)
            results.append(
                {
                    "name": cname,
                    "admin1": prov,
                    "country": "中国",
                    "latitude": lat,
                    "longitude": lon,
                }
            )

    try:
        qs = urllib.parse.urlencode({"name": kw, "count": 8, "language": "zh", "format": "json"})
        raw_bytes = _http_get_bytes(f"https://geocoding-api.open-meteo.com/v1/search?{qs}", timeout=6.0)
        data = json.loads(raw_bytes.decode("utf-8"))
        for item in data.get("results") or []:
            lat = float(item["latitude"])
            lon = float(item["longitude"])
            key = (round(lat, 2), round(lon, 2))
            if key in seen:
                continue
            seen.add(key)
            results.append(
                {
                    "name": _clean_cn_city(item.get("name", kw)),
                    "admin1": _clean_cn_city(item.get("admin1", "")),
                    "country": item.get("country", ""),
                    "latitude": lat,
                    "longitude": lon,
                }
            )
    except Exception:
        pass

    return results[:10]


def detect_location() -> Dict[str, Any]:
    for bypass in (True, False):
        try:
            raw = _http_get_bytes(
                "https://whois.pconline.com.cn/ipJson.jsp?json=true",
                timeout=4.0,
                bypass_proxy=bypass,
            )
            info = json.loads(raw.decode("gb18030", errors="replace").strip())
            city = _clean_cn_city(info.get("city", ""))
            prov = _clean_cn_city(info.get("pro", ""))
            if city:
                if city in BUILTIN_CN_CITIES:
                    p_name, lat, lon = BUILTIN_CN_CITIES[city]
                    return {
                        "city_name": city,
                        "admin1": prov or p_name,
                        "latitude": lat,
                        "longitude": lon,
                    }
                found = search_cities(city)
                if found:
                    top = found[0]
                    return {
                        "city_name": top["name"],
                        "admin1": top.get("admin1") or prov,
                        "latitude": top["latitude"],
                        "longitude": top["longitude"],
                    }
        except Exception:
            continue

    try:
        raw = _http_get_bytes("http://ip-api.com/json/?lang=zh-CN", timeout=4.0)
        info = json.loads(raw.decode("utf-8"))
        if info.get("status") == "success":
            return {
                "city_name": _clean_cn_city(info.get("city", "未知城市")),
                "admin1": _clean_cn_city(info.get("regionName", "")),
                "latitude": float(info["lat"]),
                "longitude": float(info["lon"]),
            }
    except Exception:
        pass

    return {"city_name": "武汉", "admin1": "湖北", "latitude": 30.5833, "longitude": 114.2667}


def fetch_raw_weather(lat: float, lon: float) -> Dict[str, Any]:
    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "past_days": 1,
        "forecast_days": 7,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,rain,showers,snowfall,weather_code,wind_speed_10m,is_day",
        "hourly": "temperature_2m,apparent_temperature,precipitation_probability,precipitation,rain,showers,snowfall,weather_code,wind_speed_10m,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,apparent_temperature_max,apparent_temperature_min,precipitation_sum,precipitation_probability_max,wind_speed_10m_max",
        "wind_speed_unit": "kmh",
        "timezone": "Asia/Shanghai",
    }
    qs = urllib.parse.urlencode(params)
    raw = _http_get_bytes(f"https://api.open-meteo.com/v1/forecast?{qs}", timeout=10.0)
    data = json.loads(raw.decode("utf-8"))
    data["_fetched_ts"] = time.time()
    return data


def _format_hour_label(iso_str: str, today_str: str) -> str:
    date_part, time_part = iso_str.split("T")
    return time_part if date_part == today_str else f"明日{time_part}"


def analyze_weather(raw: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    now_dt = datetime.now()
    today_str = now_dt.strftime("%Y-%m-%d")
    current_hour_prefix = now_dt.strftime("%Y-%m-%dT%H:")

    current = raw.get("current", {})
    hourly = raw.get("hourly", {})
    daily = raw.get("daily", {})

    h_times: List[str] = hourly.get("time", [])
    now_h_idx = 0
    for idx, t_str in enumerate(h_times):
        if t_str.startswith(current_hour_prefix):
            now_h_idx = idx
            break
    else:
        target_iso = now_dt.strftime("%Y-%m-%dT%H:00")
        for idx, t_str in enumerate(h_times):
            if t_str >= target_iso:
                now_h_idx = idx
                break

    d_times: List[str] = daily.get("time", [])
    today_d_idx = 1 if len(d_times) > 1 else 0
    for idx, d_str in enumerate(d_times):
        if d_str == today_str:
            today_d_idx = idx
            break

    # ---------------------------------------------------------
    # 1. 未来 48 小时逐小时天气序列 (页面一次展示24小时，向后拖动最多看48小时)
    # ---------------------------------------------------------
    h_temps = hourly.get("temperature_2m", [])
    h_feels = hourly.get("apparent_temperature", [])
    h_probs = hourly.get("precipitation_probability", [])
    h_precips = hourly.get("precipitation", [])
    h_codes = hourly.get("weather_code", [])
    h_is_day = hourly.get("is_day", [])

    hourly_48: List[Dict[str, Any]] = []
    scan_end_48 = min(len(h_times), now_h_idx + 48)
    today_date_obj = now_dt.date()
    for i in range(now_h_idx, scan_end_48):
        iso_t = h_times[i]
        d_part, t_part = iso_t.split("T")
        hh = int(t_part.split(":")[0])
        day_diff = (datetime.strptime(d_part, "%Y-%m-%d").date() - today_date_obj).days
        if day_diff <= 0:
            day_prefix = ""
        elif day_diff == 1:
            day_prefix = "明日 "
        else:
            day_prefix = "后日 "

        if i == now_h_idx:
            short_h = "现在"
        elif hh == 0 and day_diff == 1:
            short_h = "明日"
        elif hh == 0 and day_diff >= 2:
            short_h = "后日"
        else:
            short_h = f"{hh:02d}时"

        temp_v = float(h_temps[i] if i < len(h_temps) and h_temps[i] is not None else 0.0)
        feel_v = float(h_feels[i] if i < len(h_feels) and h_feels[i] is not None else temp_v)
        prob_v = int(h_probs[i] or 0) if i < len(h_probs) else 0
        mm_v = float(h_precips[i] or 0.0) if i < len(h_precips) else 0.0
        code_v = int(h_codes[i] or 0) if i < len(h_codes) else 0
        day_flag = bool(h_is_day[i]) if i < len(h_is_day) and h_is_day[i] is not None else (6 <= hh <= 18)
        w_lbl, w_ico, w_rain, w_snow, _ = get_wmo_info(code_v)
        is_wet = mm_v >= 0.15 or (prob_v >= 45 and (w_rain or w_snow)) or prob_v >= 60

        hourly_48.append(
            {
                "offset_h": i - now_h_idx,
                "iso": iso_t,
                "hour_num": hh,
                "day_diff": day_diff,
                "day_prefix": day_prefix,
                "hour_str": "现在" if i == now_h_idx else f"{hh:02d}:00",
                "short_h": short_h,
                "is_tomorrow": day_diff == 1,
                "full_time_label": "现在" if i == now_h_idx else f"{day_prefix.strip()}{hh:02d}:00",
                "temp": round(temp_v, 1),
                "feels_like": round(feel_v, 1),
                "prob": prob_v,
                "mm": round(mm_v, 1),
                "weather_label": w_lbl,
                "icon_kind": w_ico,
                "is_day": day_flag,
                "is_wet": is_wet,
            }
        )

    hourly_24 = hourly_48[:24]

    # ---------------------------------------------------------
    # 2. 未来 24 小时带伞与降雨判定
    # ---------------------------------------------------------
    cur_code = int(current.get("weather_code", 0))
    cur_label, cur_icon, cur_is_rain, cur_is_snow, _ = get_wmo_info(cur_code)
    cur_precip = float(current.get("precipitation") or 0.0)
    cur_snow = float(current.get("snowfall") or 0.0)
    is_precip_now = (cur_precip > 0.05) or cur_is_rain or cur_is_snow

    wet_items = [h for h in hourly_24 if h["is_wet"]]
    max_prob_24 = max((h["prob"] for h in hourly_24), default=0)
    total_mm_24 = sum(h["mm"] for h in hourly_24)

    # 明日是否有雨简短提示（仅在未来24h无雨时附加）
    tmr_idx = today_d_idx + 1
    tmr_note = ""
    if tmr_idx < len(d_times):
        tmr_code = int((daily.get("weather_code") or [0])[tmr_idx] or 0)
        tmr_mm = float((daily.get("precipitation_sum") or [0])[tmr_idx] or 0.0)
        tmr_prob = int((daily.get("precipitation_probability_max") or [0])[tmr_idx] or 0)
        tmr_name, _, tmr_r, tmr_s, _ = get_wmo_info(tmr_code)
        if tmr_r or tmr_s or tmr_mm >= 1.5 or tmr_prob >= 60:
            tmr_note = f"明日有{tmr_name}"

    if is_precip_now:
        stop_lbl = "夜间"
        for h in hourly_24[1:]:
            if not h["is_wet"] and h["mm"] < 0.1 and h["prob"] < 45:
                stop_lbl = h["full_time_label"]
                break
        umbrella = {
            "status": "raining_now",
            "need_umbrella": True,
            "title": f"正在{cur_label} · 出门务必带伞",
            "right_note": f"预计 {stop_lbl} 渐停",
            "max_prob": max(max_prob_24, 80),
        }
    elif wet_items:
        first_w = wet_items[0]
        last_w = wet_items[-1]
        start_lbl = first_w["full_time_label"]
        peak_item = max(wet_items, key=lambda x: (x["mm"], x["prob"]))
        p_name = peak_item["weather_label"]
        if p_name in ("晴", "少云", "多云", "阴"):
            p_name = "降雨"
        span_note = f"{start_lbl} 起 ({max_prob_24}%)" if first_w == last_w else f"{start_lbl}–{last_w['hour_str']} ({max_prob_24}%)"
        umbrella = {
            "status": "rain_soon",
            "need_umbrella": True,
            "title": f"记得带伞 · 预计有{p_name}",
            "right_note": span_note,
            "max_prob": max_prob_24,
        }
    elif max_prob_24 >= 38:
        umbrella = {
            "status": "possible_drizzle",
            "need_umbrella": True,
            "title": "建议备伞 · 局部有零星小雨可能",
            "right_note": f"最高概率 {max_prob_24}%",
            "max_prob": max_prob_24,
        }
    else:
        umbrella = {
            "status": "no_rain",
            "need_umbrella": False,
            "title": "未来 24 小时无雨 · 无需带伞",
            "right_note": tmr_note or f"降水概率 {max_prob_24}%",
            "has_tmr_warn": bool(tmr_note),
            "max_prob": max_prob_24,
        }

    # ---------------------------------------------------------
    # 3. 实时温度、体感、昨日温差与极简穿衣词
    # ---------------------------------------------------------
    cur_temp = float(current.get("temperature_2m") or 0.0)
    cur_feels = float(current.get("apparent_temperature") or cur_temp)
    cur_hum = int(current.get("relative_humidity_2m") or 0)
    cur_wind = float(current.get("wind_speed_10m") or 0.0)
    _, wind_desc = kmh_to_wind_level(cur_wind)
    is_day = bool(current.get("is_day", 1))

    d_max_list = daily.get("temperature_2m_max", [])
    d_min_list = daily.get("temperature_2m_min", [])
    today_max = float(d_max_list[today_d_idx]) if today_d_idx < len(d_max_list) else cur_temp
    today_min = float(d_min_list[today_d_idx]) if today_d_idx < len(d_min_list) else cur_temp

    yest_h_idx = now_h_idx - 24
    if 0 <= yest_h_idx < len(h_temps) and h_temps[yest_h_idx] is not None:
        diff_yest = cur_temp - float(h_temps[yest_h_idx])
    elif 1 <= today_d_idx < len(d_max_list):
        diff_yest = today_max - float(d_max_list[today_d_idx - 1])
    else:
        diff_yest = 0.0

    if diff_yest <= -1.2:
        diff_text = f"比昨天冷 {abs(diff_yest):.1f}°"
        diff_tone = "colder"
    elif diff_yest >= 1.2:
        diff_text = f"比昨天暖 {diff_yest:.1f}°"
        diff_tone = "warmer"
    else:
        diff_text = "与昨日相近"
        diff_tone = "same"

    if cur_feels <= 2.0:
        wear_short = "厚羽绒服+围巾"
    elif cur_feels <= 8.0:
        wear_short = "羽绒服 / 厚棉服"
    elif cur_feels <= 14.0:
        wear_short = "风衣 / 夹克+卫衣"
    elif cur_feels <= 20.0:
        wear_short = "单层外套 / 长袖"
    elif cur_feels <= 26.0:
        wear_short = "薄长袖 / 短袖"
    else:
        wear_short = "清凉短袖 · 防暑"

    temp_summary = {
        "temp": round(cur_temp, 1),
        "feels_like": round(cur_feels, 1),
        "today_min": round(today_min),
        "today_max": round(today_max),
        "humidity": cur_hum,
        "wind_desc": wind_desc,
        "weather_label": cur_label,
        "icon_kind": cur_icon,
        "is_day": is_day,
        "diff_text": diff_text,
        "diff_tone": diff_tone,
        "wear_short": wear_short,
    }

    # ---------------------------------------------------------
    # 4. 未来 7 天恶劣天气智能聚合 + 未来 5 天极简趋势 (明天起5天)
    # ---------------------------------------------------------
    cold_th = float(cfg.get("cold_threshold_c", 2.0))
    drop_th = float(cfg.get("temp_drop_threshold_c", 5.0))
    wind_th = float(cfg.get("wind_warn_kmh", 38.0))
    heat_th = float(cfg.get("heat_threshold_c", 35.0))

    d_codes = daily.get("weather_code", [])
    d_precips = daily.get("precipitation_sum", [])
    d_probs = daily.get("precipitation_probability_max", [])
    d_winds = daily.get("wind_speed_10m_max", [])
    d_app_mins = daily.get("apparent_temperature_min", [])

    all_days: List[Dict[str, Any]] = []
    rain_days: List[Dict[str, Any]] = []
    snow_days: List[Dict[str, Any]] = []
    storm_days: List[Dict[str, Any]] = []
    cold_days: List[Dict[str, Any]] = []
    wind_days: List[Dict[str, Any]] = []
    heat_days: List[Dict[str, Any]] = []
    max_single_drop: Optional[Dict[str, Any]] = None

    end_d_idx = min(len(d_times), today_d_idx + 7)
    for idx in range(today_d_idx, end_d_idx):
        d_str = d_times[idx]
        dt_obj = datetime.strptime(d_str, "%Y-%m-%d")
        offset = idx - today_d_idx
        if offset == 0:
            day_name = "今天"
        elif offset == 1:
            day_name = "明天"
        elif offset == 2:
            day_name = "后天"
        else:
            day_name = WEEKDAY_CN[dt_obj.weekday()]

        short_date = dt_obj.strftime("%m/%d")
        code = int(d_codes[idx] or 0) if idx < len(d_codes) else 0
        w_name, w_icon, w_rain, w_snow, _ = get_wmo_info(code)
        t_max = float(d_max_list[idx]) if idx < len(d_max_list) else 0.0
        t_min = float(d_min_list[idx]) if idx < len(d_min_list) else 0.0
        app_min = float(d_app_mins[idx]) if idx < len(d_app_mins) and d_app_mins[idx] is not None else t_min
        p_sum = float(d_precips[idx] or 0.0) if idx < len(d_precips) else 0.0
        p_prob = int(d_probs[idx] or 0) if idx < len(d_probs) else 0
        w_max = float(d_winds[idx] or 0.0) if idx < len(d_winds) else 0.0

        day_alert = "normal"
        short_tag = w_name
        meta = {
            "offset": offset,
            "day_name": day_name,
            "short_date": short_date,
            "code": code,
            "w_name": w_name,
            "t_max": t_max,
            "t_min": t_min,
            "app_min": app_min,
            "p_sum": p_sum,
            "p_prob": p_prob,
            "w_max": w_max,
        }

        if idx >= 1:
            prev_max = float(d_max_list[idx - 1])
            prev_min = float(d_min_list[idx - 1])
            drop_val = max(prev_max - t_max, prev_min - t_min)
            if drop_val >= drop_th:
                lvl = "high" if drop_val >= (drop_th + 3.0) else "medium"
                day_alert = max_level(day_alert, lvl)
                if max_single_drop is None or drop_val > max_single_drop["drop_val"]:
                    max_single_drop = {**meta, "drop_val": drop_val, "level": lvl}

        if t_min <= cold_th:
            is_frz = t_min <= -2.0 or app_min <= -5.0
            lvl = "high" if is_frz else "medium"
            day_alert = max_level(day_alert, lvl)
            cold_days.append({**meta, "is_freezing": is_frz, "level": lvl})

        if code in (95, 96, 99):
            day_alert = "high"
            short_tag = "雷暴"
            storm_days.append(meta)
        elif w_snow:
            lvl = "high" if code in (75, 86) or p_sum >= 8.0 else "medium"
            day_alert = max_level(day_alert, lvl)
            short_tag = w_name
            snow_days.append({**meta, "level": lvl})
        elif w_rain or p_sum >= 1.0 or p_prob >= 60:
            if p_sum >= 25.0 or code in (65, 66, 67, 82):
                lvl = "high"
                short_tag = "大雨"
            elif p_sum >= 8.0 or code in (63, 81):
                lvl = "medium"
                short_tag = "中雨"
            else:
                lvl = "low"
                short_tag = "小雨"
            day_alert = max_level(day_alert, "medium" if lvl != "high" else "high")
            if offset >= 1 or p_sum >= 3.0 or p_prob >= 60:
                rain_days.append({**meta, "level": lvl})

        if w_max >= wind_th:
            w_lvl_num, _ = kmh_to_wind_level(w_max)
            day_alert = max_level(day_alert, "high" if w_max >= 50.0 else "medium")
            wind_days.append({**meta, "w_lvl_num": w_lvl_num, "level": "high" if w_max >= 50.0 else "medium"})

        if t_max >= heat_th:
            day_alert = max_level(day_alert, "high" if t_max >= 37.0 else "medium")
            heat_days.append({**meta, "level": "high" if t_max >= 37.0 else "medium"})

        all_days.append(
            {
                "date": d_str,
                "short_date": short_date,
                "day_name": day_name,
                "weather_label": short_tag,
                "icon_kind": w_icon,
                "t_min": round(t_min),
                "t_max": round(t_max),
                "precip_mm": round(p_sum, 1),
                "precip_prob": p_prob,
                "alert_level": day_alert,
            }
        )

    alerts: List[Dict[str, Any]] = []
    for grp in _group_consecutive(storm_days):
        span = _format_day_span([d["day_name"] for d in grp])
        alerts.append({"level": "high", "tag": f"{span}雷暴", "detail": f"{span}有强对流雷阵雨", "sort_key": (grp[0]["offset"], 0)})

    for grp in _group_consecutive(rain_days):
        span = _format_day_span([d["day_name"] for d in grp])
        peak = max(grp, key=lambda d: (d["p_sum"], d["p_prob"]))
        lvl = "high" if any(d["level"] == "high" for d in grp) else ("medium" if any(d["level"] == "medium" for d in grp) else "low")
        r_word = "大雨" if peak["p_sum"] >= 25.0 else ("中雨" if peak["p_sum"] >= 8.0 or peak["code"] in (63, 81) else "阴雨")
        mm_note = f" {peak['p_sum']:.0f}mm" if peak["p_sum"] >= 5.0 else ""
        alerts.append(
            {
                "level": lvl,
                "tag": f"{span}{r_word}{mm_note}",
                "detail": f"{span}有降水，峰值{peak['day_name']}约 {peak['p_sum']:.1f}mm ({peak['p_prob']}%)",
                "sort_key": (grp[0]["offset"], 1),
            }
        )

    for grp in _group_consecutive(snow_days):
        span = _format_day_span([d["day_name"] for d in grp])
        peak = max(grp, key=lambda d: (1 if d["level"] == "high" else 0, d["p_sum"]))
        lvl = "high" if any(d["level"] == "high" for d in grp) else "medium"
        alerts.append(
            {
                "level": lvl,
                "tag": f"{span}{peak['w_name']}",
                "detail": f"{span}预计降雪，注意防寒防滑",
                "sort_key": (grp[0]["offset"], 0),
            }
        )

    if len(all_days) >= 2:
        cum_drop = max(
            today_max - min(d["t_max"] for d in all_days[1:]),
            today_min - min(d["t_min"] for d in all_days[1:]),
        )
    else:
        cum_drop = 0.0

    if max_single_drop is not None:
        d = max_single_drop
        alerts.append(
            {
                "level": d["level"],
                "tag": f"{d['day_name']}骤降{d['drop_val']:.0f}°C",
                "detail": f"{d['day_name']}气温单日骤降 {d['drop_val']:.1f}°C",
                "sort_key": (d["offset"], 1),
            }
        )
    elif cum_drop >= (drop_th + 2.0):
        alerts.append(
            {
                "level": "high" if cum_drop >= 9.0 else "medium",
                "tag": f"寒潮直降{cum_drop:.0f}°C",
                "detail": f"未来几天气温累计下跌 {cum_drop:.0f}°C",
                "sort_key": (1, 2),
            }
        )

    for grp in _group_consecutive(cold_days):
        span = _format_day_span([d["day_name"] for d in grp])
        coldest = min(grp, key=lambda d: d["t_min"])
        is_frz = any(d["is_freezing"] for d in grp)
        alerts.append(
            {
                "level": "high" if is_frz else "medium",
                "tag": f"{span}严寒 {coldest['t_min']:.0f}°C",
                "detail": f"{span}最低温跌至 {coldest['t_min']:.0f}°C（体感 {coldest['app_min']:.0f}°C）",
                "sort_key": (grp[0]["offset"], 1),
            }
        )

    for grp in _group_consecutive(wind_days):
        span = _format_day_span([d["day_name"] for d in grp])
        pw = max(grp, key=lambda d: d["w_max"])
        alerts.append({"level": pw["level"], "tag": f"{span}{pw['w_lvl_num']}级大风", "detail": f"阵风可达 {pw['w_max']:.0f}km/h", "sort_key": (grp[0]["offset"], 2)})

    for grp in _group_consecutive(heat_days):
        span = _format_day_span([d["day_name"] for d in grp])
        ht = max(grp, key=lambda d: d["t_max"])
        alerts.append({"level": ht["level"], "tag": f"{span}高温{ht['t_max']:.0f}°C", "detail": "注意防暑降温", "sort_key": (grp[0]["offset"], 1)})

    alerts_sorted = sorted(alerts, key=lambda a: a["sort_key"])
    fetched_ts = float(raw.get("_fetched_ts") or time.time())

    # ---------------------------------------------------------
    # 5. 明天的天气详情（全天概况 + 较今日温差 + 降雨建议 + 早/午/傍晚/夜间 4 段分时）
    # ---------------------------------------------------------
    tomorrow_detail: Optional[Dict[str, Any]] = None
    tmr_d_idx = today_d_idx + 1
    if tmr_d_idx < len(d_times):
        tmr_date_str = d_times[tmr_d_idx]
        tmr_dt = datetime.strptime(tmr_date_str, "%Y-%m-%d")
        tmr_wk = WEEKDAY_CN[tmr_dt.weekday()]
        tmr_short = tmr_dt.strftime("%m/%d")
        tmr_code = int(d_codes[tmr_d_idx] or 0) if tmr_d_idx < len(d_codes) else 0
        tmr_w_name, tmr_w_icon, tmr_is_r, tmr_is_s, _ = get_wmo_info(tmr_code)
        tmr_max = float(d_max_list[tmr_d_idx]) if tmr_d_idx < len(d_max_list) else 0.0
        tmr_min = float(d_min_list[tmr_d_idx]) if tmr_d_idx < len(d_min_list) else 0.0
        d_app_maxs = daily.get("apparent_temperature_max", [])
        tmr_app_max = float(d_app_maxs[tmr_d_idx]) if tmr_d_idx < len(d_app_maxs) and d_app_maxs[tmr_d_idx] is not None else tmr_max
        tmr_app_min = float(d_app_mins[tmr_d_idx]) if tmr_d_idx < len(d_app_mins) and d_app_mins[tmr_d_idx] is not None else tmr_min
        tmr_mm = float(d_precips[tmr_d_idx] or 0.0) if tmr_d_idx < len(d_precips) else 0.0
        tmr_prob = int(d_probs[tmr_d_idx] or 0) if tmr_d_idx < len(d_probs) else 0
        tmr_wind = float(d_winds[tmr_d_idx] or 0.0) if tmr_d_idx < len(d_winds) else 0.0
        _, tmr_wind_desc = kmh_to_wind_level(tmr_wind)

        diff_tmr = tmr_max - today_max
        if diff_tmr <= -1.5:
            tmr_diff_txt = f"降温{abs(diff_tmr):.0f}°"
        elif diff_tmr >= 1.5:
            tmr_diff_txt = f"升温{diff_tmr:.0f}°"
        else:
            tmr_diff_txt = ""

        # 扫描明天 00:00~23:00 的逐小时数据，提取降雨时段与 早/午/晚/夜 4个关键节点
        tmr_h_map: Dict[int, int] = {}
        tmr_wet_hours: List[int] = []
        for hi, h_iso in enumerate(h_times):
            if h_iso.startswith(tmr_date_str + "T"):
                hh_num = int(h_iso.split("T")[1].split(":")[0])
                tmr_h_map[hh_num] = hi
                p_i = int(h_probs[hi] or 0) if hi < len(h_probs) else 0
                m_i = float(h_precips[hi] or 0.0) if hi < len(h_precips) else 0.0
                c_i = int(h_codes[hi] or 0) if hi < len(h_codes) else 0
                _, _, r_i, s_i, _ = get_wmo_info(c_i)
                if m_i >= 0.15 or (p_i >= 45 and (r_i or s_i)) or p_i >= 60:
                    tmr_wet_hours.append(hh_num)

        if tmr_is_s:
            rain_tip = f"有{tmr_w_name} · 注意防滑"
            need_umb_tmr = True
        elif tmr_wet_hours or tmr_is_r or tmr_mm >= 1.0 or tmr_prob >= 60:
            need_umb_tmr = True
            if len(tmr_wet_hours) >= 14:
                window_txt = "全天有雨"
            elif tmr_wet_hours:
                window_txt = f"{tmr_wet_hours[0]:02d}–{min(23, tmr_wet_hours[-1]+1):02d}时有雨"
            else:
                window_txt = f"降水{tmr_prob}%"
            mm_txt = f" {tmr_mm:.0f}mm" if tmr_mm >= 2.0 else ""
            rain_tip = f"{window_txt}{mm_txt} · 记得带伞"
        else:
            need_umb_tmr = False
            rain_tip = "明日无需带伞"

        periods: List[Dict[str, Any]] = []
        for p_title, hh_target in (("早晨", 8), ("午后", 13), ("傍晚", 18), ("夜间", 22)):
            hi = tmr_h_map.get(hh_target)
            if hi is not None:
                pt_temp = round(float(h_temps[hi] if hi < len(h_temps) and h_temps[hi] is not None else tmr_max))
                pt_prob = int(h_probs[hi] or 0) if hi < len(h_probs) else 0
                pt_code = int(h_codes[hi] or 0) if hi < len(h_codes) else tmr_code
                pt_lbl, pt_ico, _, _, _ = get_wmo_info(pt_code)
                pt_day = bool(h_is_day[hi]) if hi < len(h_is_day) and h_is_day[hi] is not None else (hh_target < 19)
            else:
                pt_temp = round(tmr_max if hh_target == 13 else tmr_min)
                pt_prob = tmr_prob
                pt_lbl, pt_ico, pt_day = tmr_w_name, tmr_w_icon, (hh_target < 19)
            periods.append(
                {
                    "name": p_title,
                    "hour": f"{hh_target:02d}时",
                    "temp": pt_temp,
                    "prob": pt_prob,
                    "weather_label": pt_lbl,
                    "icon_kind": pt_ico,
                    "is_day": pt_day,
                }
            )

        tomorrow_detail = {
            "title": f"明天 · {tmr_wk}",
            "short_date": tmr_short,
            "weather_label": tmr_w_name,
            "icon_kind": tmr_w_icon,
            "t_min": round(tmr_min),
            "t_max": round(tmr_max),
            "app_min": round(tmr_app_min),
            "app_max": round(tmr_app_max),
            "precip_mm": round(tmr_mm, 1),
            "precip_prob": tmr_prob,
            "wind_desc": tmr_wind_desc,
            "diff_txt": tmr_diff_txt,
            "rain_tip": rain_tip,
            "need_umbrella": need_umb_tmr,
            "periods": periods,
        }

    # 既然“明天”已有独立详情模块，底部趋势列表展示“后天”起连续 5 天（完整覆盖未来 7 天且不重复）
    future_5 = all_days[2:7] if len(all_days) >= 7 else all_days[1:6]
    global_min_t = min((d["t_min"] for d in all_days), default=0)
    global_max_t = max((d["t_max"] for d in all_days), default=15)

    return {
        "fetched_ts": fetched_ts,
        "updated_time": datetime.fromtimestamp(fetched_ts).strftime("%H:%M"),
        "umbrella": umbrella,
        "temp_summary": temp_summary,
        "hourly_24": hourly_24,
        "hourly_48": hourly_48,
        "tomorrow_detail": tomorrow_detail,
        "alerts": alerts_sorted,
        "forecast_days": future_5,
        "week_t_min": global_min_t,
        "week_t_max": global_max_t,
    }


def _format_day_span(day_names: List[str]) -> str:
    if not day_names:
        return ""
    if len(day_names) == 1:
        return day_names[0]
    if day_names == ["明天", "后天"]:
        return "明后天"
    if day_names == ["今天", "明天"]:
        return "今明"
    return f"{day_names[0]}~{day_names[-1]}"


def _group_consecutive(items: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    if not items:
        return []
    groups: List[List[Dict[str, Any]]] = [[items[0]]]
    for item in items[1:]:
        if item["offset"] == groups[-1][-1]["offset"] + 1:
            groups[-1].append(item)
        else:
            groups.append([item])
    return groups


def max_level(a: str, b: str) -> str:
    rank = {"normal": 0, "low": 1, "medium": 2, "high": 3}
    return a if rank.get(a, 0) >= rank.get(b, 0) else b
