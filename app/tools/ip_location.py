"""IP 归属地查询工具（ip-api.com，免 Key）。"""

import ipaddress
import urllib.parse
from typing import Annotated

from pydantic import Field

from app.tools.common import error_text, http_get_json
from app.tools.registry import tools

@tools.action(
    "查询 IP 的归属地（国家/省/市/运营商/经纬度）。用户问「我在哪」这类要先定位的问题，"
    "或问「现在/今天的天气」又没说城市时，先调这个拿到所在地，再调 query_weather。"
    "不传 ip 默认查本机出口 IP；内网/回环地址（192.168.x.x、127.x.x.x）查不到公网归属地。"
)
def query_ip_location(
    ip: Annotated[str | None, Field(description="要查询的 IP 地址，如 114.247.50.2；不传则查询本机出口 IP")] = None,
) -> str:
    target = (ip or "").strip()
    if target:
        try:
            addr = ipaddress.ip_address(target)
        except ValueError:
            return f"「{target}」不是合法的 IP 地址。"
        if addr.is_private or addr.is_loopback:
            return f"{target} 是内网/回环地址，查不到公网归属地；不传 ip 参数可查本机出口 IP。"
    # 免费层只有 HTTP（HTTPS 要付费），返回字段一次取齐
    url = "http://ip-api.com/json/" + urllib.parse.quote(target) + "?lang=zh-CN&fields=status,message,country,regionName,city,lat,lon,isp,query"
    try:
        data = http_get_json(url)
    except Exception as exc:
        return f"IP 归属地查询失败：{error_text(exc)}"
    if data.get("status") != "success":
        return f"IP 归属地查询失败：{data.get('message', '未知原因')}"
    place = " ".join(str(data[k]) for k in ("country", "regionName", "city") if data.get(k))
    info = f"IP {data.get('query') or target or '本机出口 IP'} 归属地：{place or '未知位置'}"
    info += f"（纬度 {data.get('lat')}，经度 {data.get('lon')}"
    if data.get("isp"):
        info += f"，运营商 {data['isp']}"
    return info + "）"
