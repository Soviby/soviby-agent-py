"""天气查询工具（Open-Meteo 地理编码 + 预报，免 Key）。"""

import urllib.parse
from typing import Annotated, Any

from pydantic import Field

from app.tools.common import error_text, http_get_json
from app.tools.registry import tools

# Open-Meteo 返回的天气是 WMO 数字代码，翻成中文
_WMO = {
    0: "晴", 1: "基本晴", 2: "局部多云", 3: "阴",
    45: "雾", 48: "雾凇",
    51: "轻毛毛雨", 53: "中毛毛雨", 55: "浓毛毛雨", 56: "轻冻毛毛雨", 57: "冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨", 66: "轻冻雨", 67: "冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "小阵雨", 81: "阵雨", 82: "强阵雨", 85: "小阵雪", 86: "大阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "雷阵雨伴大冰雹",
}

def _wind_dir(deg: float) -> str:
    dirs = ["北", "东北", "东", "东南", "南", "西南", "西", "西北"]
    return dirs[int((deg % 360) // 45) % 8] + "风"

def _wind_level(kmh: float) -> str:
    bounds = (1, 5, 11, 19, 28, 38, 49, 61, 74, 88, 102, 117)  # 蒲福风级的 km/h 上界
    for level, upper in enumerate(bounds):
        if kmh < upper:
            return f"{level} 级"
    return "12 级以上"

def _geocode(city: str) -> tuple[float, float, str]:
    # 城市名 → 经纬度（Open-Meteo 地理编码，免 Key）。找不到抛 LookupError
    url = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
        {"name": city, "count": 1, "language": "zh", "format": "json"}
    )
    results = http_get_json(url).get("results") or []
    if not results and city.endswith("市"):
        # 模型常传「广州市」这类带「市」的全称，地理库里收录的是简称，去掉再试一次
        return _geocode(city[:-1])
    if not results:
        raise LookupError(f"没有找到城市「{city}」，请换个说法再试（如 深圳市、北京）。")
    top = results[0]
    where = "，".join(str(top[k]) for k in ("admin1", "country") if top.get(k))
    return float(top["latitude"]), float(top["longitude"]), where

def _locate_by_ip() -> dict[str, Any]:
    # 本机出口 IP 定位（复用 ip-api.com）。失败抛异常，由 query_weather 兜成错误文案
    url = "http://ip-api.com/json/?lang=zh-CN&fields=status,message,country,regionName,city,lat,lon"
    data = http_get_json(url)
    if data.get("status") != "success":
        raise RuntimeError(str(data.get("message", "未知原因")))
    return data

@tools.action(
    "查询天气：当前实况 + 未来三天预报。city 传城市名（如 深圳市、北京）；"
    "用户问「现在/今天的天气」又没说城市时，先调 query_ip_location 查所在地，再把城市名传进来；"
    "city 不传则按本机出口 IP 自动定位。"
)
def query_weather(
    city: Annotated[str | None, Field(description="城市名，如 深圳市、北京；不传则按本机出口 IP 自动定位")] = None,
) -> str:
    label = ""
    try:
        if city and city.strip():
            name = city.strip()
            lat, lon, where = _geocode(name)
            label = f"{name}（{where}）" if where else name
        else:
            located = _locate_by_ip()
            lat, lon = float(located["lat"]), float(located["lon"])
            label = " ".join(str(located[k]) for k in ("country", "regionName", "city") if located.get(k))
        query = urllib.parse.urlencode({
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,wind_direction_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "auto",
            "forecast_days": 3,
        })
        data = http_get_json(f"https://api.open-meteo.com/v1/forecast?{query}")
    except LookupError as exc:
        return str(exc)
    except Exception as exc:
        return f"天气查询失败：{error_text(exc)}"
    cur = data.get("current", {})
    desc = _WMO.get(cur.get("weather_code"), "未知")
    speed = float(cur.get("wind_speed_10m") or 0)
    wind = f"{_wind_dir(float(cur.get('wind_direction_10m') or 0))} {_wind_level(speed)}"
    lines = [
        f"{label}当前天气：{desc}，气温 {cur.get('temperature_2m')}°C（体感 {cur.get('apparent_temperature')}°C），"
        f"湿度 {cur.get('relative_humidity_2m')}%，{wind}（风速 {speed:g} km/h）。",
    ]
    daily = data.get("daily", {})
    marks = ("今天", "明天", "后天")
    for i, day in enumerate(daily.get("time", [])[:3]):
        codes = daily.get("weather_code") or []
        code = codes[i] if i < len(codes) else None
        tmin = (daily.get("temperature_2m_min") or (None, None, None))[i]
        tmax = (daily.get("temperature_2m_max") or (None, None, None))[i]
        prob = (daily.get("precipitation_probability_max") or (None, None, None))[i]
        line = f"{marks[i]}（{day}）{_WMO.get(code, '未知')}，{tmin}~{tmax}°C"
        if prob is not None:
            line += f"，降水概率 {prob}%"
        lines.append(line)
    return "\n".join(lines)
