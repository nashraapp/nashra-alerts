"""Deterministic hazard rules. Pure: no network, no clock (time is passed in), so every threshold is tested.

Levels: "info" (معلومة), "alert" (تنبيه), "critical" (تحذير مهم). During the person's quiet hours the app shows
only "critical" and drops the rest; the server only labels the level.

The thresholds are Nashra's product thresholds, not the Egyptian Meteorological Authority's criteria. Forecast
windows are hourly: "soon" means "within the next hours", never minutes.
"""

import math
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from .cells import Cell

HOUR = 3600
LTR = "⁦"  # left-to-right isolate: numbers and units stay readable inside Arabic
END = "⁩"


CAIRO = ZoneInfo("Africa/Cairo")


def n(value: float) -> str:
    return f"{LTR}{round(value)}{END}"


def _clock(t: int) -> tuple[str, str]:
    """An hour on Egypt's clock: ("⁦2⁩ م", "2 PM")."""
    h = datetime.fromtimestamp(t, CAIRO).hour
    twelve = h % 12 or 12
    return f"{LTR}{twelve}{END} {'ص' if h < 12 else 'م'}", f"{twelve} {'AM' if h < 12 else 'PM'}"


def when(rows: list[dict], now: int) -> tuple[str, str]:
    """When the matching hourly rows happen, in words: ("دلوقتي ولحد ⁦5⁩ م", "now until 5 PM") or
    ("من ⁦2⁩ م لـ⁦5⁩ م", "from 2 PM to 5 PM")."""
    start, end = rows[0]["t"], rows[-1]["t"] + HOUR
    end_ar, end_en = _clock(end)
    if start <= now:
        return f"دلوقتي ولحد {end_ar}", f"now until {end_en}"
    start_ar, start_en = _clock(start)
    return f"من {start_ar} لـ{end_ar}", f"from {start_en} to {end_en}"


@dataclass(frozen=True)
class Event:
    key: str  # one event is pushed once; a later run with the same key is a duplicate
    cell: str
    kind: str
    level: str
    title_ar: str
    body_ar: str
    title_en: str
    body_en: str
    expires: int  # unix seconds; the app drops it after this
    source: str
    audience: str = "all"  # "all", or "dust_sensitive" for the «التراب بيضايقني» setting
    extra: dict = field(default_factory=dict)


def _window(hours: list[dict], now: int, within_h: int) -> list[dict]:
    """The hourly rows that overlap [now, now + within_h hours)."""
    return [h for h in hours if h["t"] + HOUR > now and h["t"] < now + within_h * HOUR]


def _v(h: dict, key: str) -> float:
    value = h.get(key)
    return float(value) if value is not None else math.nan


def _ge(h: dict, key: str, limit: float) -> bool:
    return _v(h, key) >= limit  # NaN compares False: a missing value never triggers


def agree(h: dict, mm: float) -> bool:
    """At least two forecast models give [mm] or more of rain in this hour."""
    return sum(1 for v in h.get("rain_models") or [] if v is not None and v >= mm) >= 2


def weather_events(cell: Cell, hours: list[dict], now: int) -> list[Event]:
    out: list[Event] = []
    near = _window(hours, now, 1)
    soon2 = _window(hours, now, 2)
    soon3 = _window(hours, now, 3)
    soon6 = _window(hours, now, 6)
    expires = now + 3 * HOUR

    # Rain: a wet hour within two hours that follows a dry one (or starts the window). Two of the three models
    # agreeing is enough; Egypt's showers are short and the probability rarely reaches 60%.
    def wet(h: dict) -> bool:
        likely = _ge(h, "precipitation_probability", 60) and _ge(h, "precipitation", 0.3)
        return likely or agree(h, 0.1)

    heavy_now = [h for h in near if _ge(h, "precipitation", 10)]
    heavy3 = [h for h in soon3 if _ge(h, "precipitation", 4) or agree(h, 2)]
    if heavy_now or heavy3:
        first = (heavy_now or heavy3)[0]
        total3 = sum(_v(h, "precipitation") for h in soon3 if not math.isnan(_v(h, "precipitation")))
        critical = bool(heavy_now) or (total3 >= 30 and bool(near))
        at_ar, at_en = when(heavy_now or heavy3, now)
        out.append(
            Event(
                key=f"heavy_rain:{cell.id}:{first['t']}",
                cell=cell.id,
                kind="heavy_rain",
                level="critical" if critical else "alert",
                title_ar="مطر غزير متوقع",
                body_ar=f"مطر غزير في منطقتك {at_ar}؛ ابعد عن أماكن تجمع الميه.",
                title_en="Heavy rain expected",
                body_en=f"Heavy rain in your area {at_en}; keep away from places where water collects.",
                expires=expires,
                source="Open-Meteo",
            )
        )
    else:
        for i, h in enumerate(soon2):
            prev = soon2[i - 1] if i > 0 else None
            if wet(h) and (prev is None or not wet(prev)):
                at_ar, at_en = when([r for r in soon2[i:] if wet(r)], now)
                out.append(
                    Event(
                        key=f"rain:{cell.id}:{h['t']}",
                        cell=cell.id,
                        kind="rain",
                        level="alert",
                        title_ar="مطر محتمل قريب",
                        body_ar=f"مطر متوقع في منطقتك {at_ar}؛ خد شمسية لو هتخرج.",
                        title_en="Rain likely soon",
                        body_en=f"Rain is forecast in your area {at_en}; take an umbrella if you go out.",
                        expires=expires,
                        source="Open-Meteo",
                    )
                )
                break

    thunder = [h for h in soon3 if h.get("weather_code") in (95, 96, 97, 99)]
    if thunder:
        at_ar, at_en = when(thunder, now)
        out.append(
            Event(
                key=f"thunder:{cell.id}:{thunder[0]['t']}",
                cell=cell.id,
                kind="thunder",
                level="critical" if thunder[0] in near else "alert",
                title_ar="رعد وبرق محتملين",
                body_ar=f"عواصف رعدية متوقعة {at_ar}؛ لو سمعت رعد، ادخل مبنى مقفول.",
                title_en="Thunderstorms possible",
                body_en=f"Thunderstorms are forecast {at_en}; if you hear thunder, go inside a closed building.",
                expires=expires,
                source="Open-Meteo",
            )
        )

    dusty = [h for h in soon3 if _ge(h, "dust", 150) and (_ge(h, "wind_speed_10m", 30) or _ge(h, "wind_gusts_10m", 40))]
    if dusty:
        severe = any(_ge(h, "dust", 500) and _ge(h, "wind_gusts_10m", 60) for h in near)
        at_ar, at_en = when(dusty, now)
        out.append(
            Event(
                key=f"dusty_wind:{cell.id}:{dusty[0]['t']}",
                cell=cell.id,
                kind="dusty_wind",
                level="critical" if severe else "alert",
                title_ar="رياح محمّلة بالتراب متوقعة",
                body_ar=f"تراب ورياح في منطقتك {at_ar}؛ قلّل المجهود برّه لو التراب بيضايقك.",
                title_en="Dusty winds expected",
                body_en=f"Dust and wind in your area {at_en}; limit effort outdoors if dust bothers you.",
                expires=expires,
                source="CAMS via Open-Meteo",
            )
        )
    else:
        gusty = [h for h in soon3 if _ge(h, "wind_gusts_10m", 50)]
        if gusty:
            at_ar, at_en = when(gusty, now)
            out.append(
                Event(
                    key=f"wind:{cell.id}:{gusty[0]['t']}",
                    cell=cell.id,
                    kind="wind",
                    level="critical" if any(_ge(h, "wind_gusts_10m", 70) for h in near) else "alert",
                    title_ar="هبّات رياح قوية متوقعة",
                    body_ar=f"هبّات قوية {at_ar}؛ ثبّت الحاجات الخفيفة في البلكونة، وخد بالك لو هتخرج.",
                    title_en="Strong gusts expected",
                    body_en=f"Strong gusts {at_en}; secure light things on the balcony and take care if you go out.",
                    expires=expires,
                    source="Open-Meteo",
                )
            )

    # «التراب بيضايقني»: a lower bar, only for people who turned it on.
    sensitive = [h for h in soon3 if _ge(h, "dust", 75) or _ge(h, "us_aqi", 101)]
    if sensitive and not dusty:
        at_ar, at_en = when(sensitive, now)
        out.append(
            Event(
                key=f"dust_sensitive:{cell.id}:{sensitive[0]['t']}",
                cell=cell.id,
                kind="dust_sensitive",
                level="alert",
                title_ar="الجو ممكن يضايق حساسيتك",
                body_ar=f"تراب في الجو {at_ar}؛ قلّل المجهود برّه في الوقت ده.",
                title_en="The air may bother your allergies",
                body_en=f"Dust in the air {at_en}; limit effort outdoors during that time.",
                expires=expires,
                source="CAMS via Open-Meteo",
                audience="dust_sensitive",
            )
        )

    out += _temperature(cell, soon6, near, now)
    return out


def _temperature(cell: Cell, soon6: list[dict], near: list[dict], now: int) -> list[Event]:
    out = []
    for i in range(len(soon6) - 1):
        a, b = soon6[i], soon6[i + 1]
        if _ge(a, "apparent_temperature", 40) and _ge(b, "apparent_temperature", 40):
            peak = max(_v(h, "apparent_temperature") for h in soon6 if not math.isnan(_v(h, "apparent_temperature")))
            at_ar, at_en = when([h for h in soon6[i:] if _ge(h, "apparent_temperature", 40)], now)
            out.append(
                Event(
                    key=f"heat:{cell.id}:{a['t']}",
                    cell=cell.id,
                    kind="heat",
                    level="critical" if peak >= 45 and a in near else "alert",
                    title_ar="حر شديد متوقع",
                    body_ar=f"المحسوسة هتوصل {n(peak)}° {at_ar}؛ قلّل المجهود وخليك في مكان أبرد.",
                    title_en="Extreme heat expected",
                    body_en=f"It will feel like {round(peak)}° {at_en}; limit effort and stay somewhere cooler.",
                    expires=now + 6 * HOUR,
                    source="Open-Meteo",
                )
            )
            break
    for i in range(len(soon6) - 1):
        a, b = soon6[i], soon6[i + 1]
        if _v(a, "apparent_temperature") <= 5 and _v(b, "apparent_temperature") <= 5:
            low = min(_v(h, "apparent_temperature") for h in soon6 if not math.isnan(_v(h, "apparent_temperature")))
            at_ar, at_en = when([h for h in soon6[i:] if _v(h, "apparent_temperature") <= 5], now)
            out.append(
                Event(
                    key=f"cold:{cell.id}:{a['t']}",
                    cell=cell.id,
                    kind="cold",
                    level="critical" if low <= 0 and a in near else "alert",
                    title_ar="برد شديد متوقع",
                    body_ar=f"المحسوسة هتنزل لـ{n(low)}° {at_ar}؛ البس طبقات وقلّل الوقت برّه.",
                    title_en="Severe cold expected",
                    body_en=f"It will feel like {round(low)}° {at_en}; wear layers and limit time outdoors.",
                    expires=now + 6 * HOUR,
                    source="Open-Meteo",
                )
            )
            break
    return out


# --- Earthquakes -------------------------------------------------------------------------------------------------


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def quake_level(mag: float, dist_km: float) -> str | None:
    if (mag >= 5.5 and dist_km <= 100) or (mag >= 6.5 and dist_km <= 300):
        return "critical"
    if (mag >= 4 and dist_km <= 100) or (mag >= 5 and dist_km <= 300) or (mag >= 6 and dist_km <= 700):
        return "alert"
    return None


def quake_events(cells: list[Cell], quakes: list[dict], now: int, event_time) -> list[Event]:
    """[event_time] turns a quake's time string into unix seconds. Only events at most an hour old: catalogs publish
    quakes outside the US about 20 minutes late, and an older one is history, not news."""
    out = []
    for q in quakes:
        if now - event_time(q["time"]) > HOUR:
            continue
        for cell in cells:
            d = km(cell.lat, cell.lon, q["lat"], q["lon"])
            level = quake_level(q["mag"], d)
            if level is None:
                continue
            mag = f"{LTR}{q['mag']:.1f}{END}"
            dist = f"{LTR}{round(d)} كم{END}"
            out.append(
                Event(
                    key=f"quake:{q['id']}:{cell.id}",
                    cell=cell.id,
                    kind="earthquake",
                    level=level,
                    title_ar="زلزال اتسجّل قريب من منطقتك",
                    body_ar=f"بقوة {mag} وعلى بُعد حوالي {dist}؛ ده تقرير بعد حدوثه.",
                    title_en="Earthquake recorded near your area",
                    body_en=f"Magnitude {q['mag']:.1f}, about {round(d)} km away; this is a report after it happened.",
                    expires=now + 2 * HOUR,
                    source=q["source"],
                    extra={"mag": q["mag"], "km": round(d)},
                )
            )
    return out


# --- Rain reports from people -----------------------------------------------------------------------------------

CROWD_WINDOW = 15 * 60
CROWD_MIN = 3


def crowd_events(reports: list[dict], now: int) -> list[Event]:
    """Rain in a cell once three different installs reported it in the last 15 minutes. Reports never make it
    heavy or critical: they say it is raining, not how much."""
    installs: dict[str, set[str]] = {}
    for r in reports:
        if now - CROWD_WINDOW <= r["at"] <= now:
            installs.setdefault(r["cell"], set()).add(r["install"])
    return [
        Event(
            key=f"crowd_rain:{cell}:{now // CROWD_WINDOW}",
            cell=cell,
            kind="rain",
            level="info",
            title_ar="بتمطر دلوقتي حواليك",
            body_ar="وصلتنا بلاغات مطر من الناس في منطقة بيتك خلال آخر ربع ساعة. دي بلاغات، مش توقعات.",
            title_en="Rain reported nearby",
            body_en="People have reported rain around your home in the last 15 minutes. These are community reports, not a forecast.",
            expires=now + HOUR,
            source="community_reports",
            extra={"reports": len(ids)},
        )
        for cell, ids in sorted(installs.items())
        if len(ids) >= CROWD_MIN
    ]


# --- Official warnings (EMA CAP) ---------------------------------------------------------------------------------


def point_in_polygon(lat: float, lon: float, polygon: list[tuple[float, float]]) -> bool:
    inside = False
    j = len(polygon) - 1
    for i in range(len(polygon)):
        yi, xi = polygon[i]
        yj, xj = polygon[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


GOVERNORATES_AR = {
    "Cairo": "القاهرة", "Giza": "الجيزة", "Qalyubia": "القليوبية", "Alexandria": "الإسكندرية", "Beheira": "البحيرة",
    "Gharbia": "الغربية", "Monufia": "المنوفية", "Sharqia": "الشرقية", "Dakahlia": "الدقهلية",
    "Kafr El Sheikh": "كفر الشيخ", "Damietta": "دمياط", "Port Said": "بورسعيد", "Ismailia": "الإسماعيلية",
    "Suez": "السويس", "North Sinai": "شمال سيناء", "South Sinai": "جنوب سيناء", "Faiyum": "الفيوم",
    "Beni Suef": "بني سويف", "Minya": "المنيا", "Asyut": "أسيوط", "Sohag": "سوهاج", "Qena": "قنا", "Luxor": "الأقصر",
    "Aswan": "أسوان", "Red Sea": "البحر الأحمر", "Matruh": "مطروح", "New Valley": "الوادي الجديد",
}


def warning_cells(warning: dict, cells: list[Cell]) -> list[Cell]:
    """Cells a warning covers: by its polygons, or by naming the cell's governorate in an area description."""
    hit = []
    for cell in cells:
        for area in warning["areas"]:
            in_poly = any(point_in_polygon(cell.lat, cell.lon, p) for p in area["polygons"] if len(p) >= 3)
            named = GOVERNORATES_AR.get(cell.governorate, "\0") in area["desc"]
            if in_poly or named:
                hit.append(cell)
                break
    return hit


def warning_level(w: dict) -> str:
    if (
        w["severity"] in ("Extreme", "Severe")
        and w["urgency"] in ("Immediate", "Expected")
        and w["certainty"] in ("Observed", "Likely")
    ):
        return "critical"
    return "info" if w["severity"] == "Minor" else "alert"


def warning_events(warnings: list[dict], cells: list[Cell], now: int, parse_time) -> list[Event]:
    out = []
    for w in warnings:
        if w["status"] != "Actual" or w["scope"] != "Public" or w["msg_type"] == "Cancel":
            continue
        expires = parse_time(w["expires"]) if w["expires"] else now + 12 * HOUR
        if expires <= now:
            continue
        headline = w["headline"] or w["event"]
        for cell in warning_cells(w, cells):
            out.append(
                Event(
                    key=f"{w['id']}:{cell.id}",
                    cell=cell.id,
                    kind="official",
                    level=warning_level(w),
                    title_ar="تحذير من الأرصاد",
                    body_ar=headline or "الأرصاد أصدرت تحذير لمنطقتك؛ شوف التعليمات.",
                    title_en="Warning from the Meteorological Authority",
                    body_en="The Egyptian Meteorological Authority issued a warning for your area.",
                    expires=expires,
                    source="Egyptian Meteorological Authority",
                    extra={"event": w["event"], "severity": w["severity"]},
                )
            )
    return out
