"""Fetching from the trusted sources. Network only: every rule lives in rules.py."""

import json
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from .cells import Cell

USER_AGENT = "nashra-alerts/1.0 (+https://github.com/nashraapp/nashra-alerts)"
TIMEOUT = 30

EMA_FEED = "https://cap-sources.s3.amazonaws.com/eg-ema-ar/rss.xml"
EMSC_QUERY = "https://www.seismicportal.eu/fdsnws/event/1/query"
USGS_FEED = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_day.geojson"
FORECAST = "https://api.open-meteo.com/v1/forecast"
AIR = "https://air-quality-api.open-meteo.com/v1/air-quality"

HOURLY = [
    "precipitation",
    "precipitation_probability",
    "weather_code",
    "cloud_cover",
    "wind_speed_10m",
    "wind_gusts_10m",
    "apparent_temperature",
]
AIR_HOURLY = ["dust", "us_aqi"]
# The default model for Egypt (ICON) missed the 2026-12-02 showers that ECMWF and GFS saw, so rain is read from all three.
RAIN_MODELS = ["ecmwf_ifs025", "gfs_global", "icon_global"]


def _get(url: str, params: dict | None = None) -> bytes:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


# --- Open-Meteo: one request for every cell, hourly, the next 12 hours. -----------------------------------------


def forecast(cells: list[Cell]) -> dict[str, dict]:
    common = {
        "latitude": ",".join(f"{c.lat:.3f}" for c in cells),
        "longitude": ",".join(f"{c.lon:.3f}" for c in cells),
        "timezone": "UTC",
        "timeformat": "unixtime",
        "forecast_hours": 12,
    }
    weather = json.loads(_get(FORECAST, {**common, "hourly": ",".join(HOURLY)}))
    air = json.loads(_get(AIR, {**common, "hourly": ",".join(AIR_HOURLY)}))
    rain = json.loads(_get(FORECAST, {**common, "hourly": "precipitation", "models": ",".join(RAIN_MODELS)}))
    weather, air, rain = ([x] if isinstance(x, dict) else x for x in (weather, air, rain))
    out: dict[str, dict] = {}
    for cell, w, a, r in zip(cells, weather, air, rain, strict=True):
        hourly = dict(w["hourly"])
        times = hourly.pop("time")
        air_by_time = dict(zip(a["hourly"]["time"], zip(a["hourly"]["dust"], a["hourly"]["us_aqi"], strict=True)))
        rain_by_time = {
            t: [r["hourly"][f"precipitation_{m}"][i] for m in RAIN_MODELS] for i, t in enumerate(r["hourly"]["time"])
        }
        hours = []
        for i, t in enumerate(times):
            dust, aqi = air_by_time.get(t, (None, None))
            row = {k: hourly[k][i] for k in HOURLY}
            hours.append({"t": t, **row, "dust": dust, "us_aqi": aqi, "rain_models": rain_by_time.get(t, [])})
        out[cell.id] = {"hours": hours}
    return out


# --- Earthquakes: EMSC first (Mediterranean focus), USGS as a fallback. -----------------------------------------


def earthquakes(now: datetime) -> list[dict]:
    """Events of the last two hours around Egypt, newest first: {id, source, time, mag, lat, lon, place}."""
    try:
        data = json.loads(
            _get(
                EMSC_QUERY,
                {
                    "format": "json",
                    "starttime": (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S"),
                    "minmagnitude": 3.5,
                    "minlat": 18,
                    "maxlat": 37,
                    "minlon": 20,
                    "maxlon": 40,
                    "orderby": "time",
                    "limit": 50,
                },
            )
        )
        return [_emsc(f) for f in data.get("features", [])]
    except Exception as e:  # noqa: BLE001 - any EMSC failure falls back to USGS
        print(f"EMSC unavailable ({e}); using USGS")
    data = json.loads(_get(USGS_FEED))
    return [q for q in (_usgs(f) for f in data.get("features", [])) if 18 <= q["lat"] <= 37 and 20 <= q["lon"] <= 40]


def _emsc(f: dict) -> dict:
    p = f["properties"]
    return {
        "id": f"emsc:{p.get('unid') or f.get('id')}",
        "source": "EMSC",
        "time": p["time"],
        "mag": float(p["mag"]),
        "lat": float(p["lat"]),
        "lon": float(p["lon"]),
        "place": p.get("flynn_region", ""),
    }


def _usgs(f: dict) -> dict:
    p = f["properties"]
    lon, lat, _ = f["geometry"]["coordinates"]
    return {
        "id": f"usgs:{f['id']}",
        "source": "USGS",
        "time": datetime.fromtimestamp(p["time"] / 1000, timezone.utc).isoformat(),
        "mag": float(p["mag"]),
        "lat": float(lat),
        "lon": float(lon),
        "place": p.get("place", ""),
    }


# --- Egyptian Meteorological Authority: the official CAP feed. -------------------------------------------------

CAP = {"cap": "urn:oasis:names:tc:emergency:cap:1.2"}


def ema_warnings() -> list[dict]:
    """Active official warnings: {id, sent, expires, event, severity, urgency, certainty, headline, description,
    areas: [{desc, polygons: [[(lat, lon)...]]}]}. An empty list means none are published, not that all is safe."""
    rss = ET.fromstring(_get(EMA_FEED))
    out = []
    for item in rss.iter("item"):
        link = (item.findtext("link") or "").strip()
        if not link:
            continue
        try:
            out.append(parse_cap(_get(link)))
        except Exception as e:  # noqa: BLE001 - one broken alert must not hide the others
            print(f"CAP {link} skipped: {e}")
    return out


def parse_cap(xml: bytes) -> dict:
    root = ET.fromstring(xml)
    info = next((i for i in root.findall("cap:info", CAP) if (i.findtext("cap:language", "", CAP) or "").startswith("ar")), None)
    info = info if info is not None else root.find("cap:info", CAP)
    areas = []
    for area in info.findall("cap:area", CAP):
        polygons = []
        for poly in area.findall("cap:polygon", CAP):
            pts = [tuple(float(v) for v in pair.split(",")) for pair in (poly.text or "").split()]
            polygons.append(pts)
        areas.append({"desc": area.findtext("cap:areaDesc", "", CAP), "polygons": polygons})
    return {
        "id": f"ema:{root.findtext('cap:identifier', '', CAP)}",
        "status": root.findtext("cap:status", "", CAP),
        "msg_type": root.findtext("cap:msgType", "", CAP),
        "scope": root.findtext("cap:scope", "", CAP),
        "references": root.findtext("cap:references", "", CAP),
        "sent": root.findtext("cap:sent", "", CAP),
        "expires": info.findtext("cap:expires", "", CAP),
        "event": info.findtext("cap:event", "", CAP),
        "severity": info.findtext("cap:severity", "", CAP),
        "urgency": info.findtext("cap:urgency", "", CAP),
        "certainty": info.findtext("cap:certainty", "", CAP),
        "headline": info.findtext("cap:headline", "", CAP),
        "description": info.findtext("cap:description", "", CAP),
        "areas": areas,
    }
