"""The areas Nashra watches: a quarter-degree grid (about 25-28 km) over Egypt's towns.

A device never sends its position anywhere. It works out its own cell from its saved place with the same formula
as `cell_id` and subscribes to that cell's topic; the server only knows which cells exist.
"""

import math
from dataclasses import dataclass

STEP = 0.25


def cell_id(lat: float, lon: float) -> str:
    """The cell a point falls in, e.g. 30.226, 31.127 -> "120_124". The app uses the same formula."""
    return f"{math.floor(lat / STEP)}_{math.floor(lon / STEP)}"


def topic(cell: str) -> str:
    return f"area_{cell}"


@dataclass(frozen=True)
class Cell:
    id: str
    name_ar: str
    name_en: str
    governorate: str
    lat: float
    lon: float


# One town per governorate capital plus the big towns around them. The forecast is taken at the town itself.
_TOWNS = [
    ("القاهرة", "Cairo", "Cairo", 30.044, 31.236),
    ("مدينة نصر", "Nasr City", "Cairo", 30.056, 31.330),
    ("حلوان", "Helwan", "Cairo", 29.850, 31.334),
    ("القاهرة الجديدة", "New Cairo", "Cairo", 30.030, 31.470),
    ("الجيزة", "Giza", "Giza", 30.013, 31.209),
    ("السادس من أكتوبر", "6th of October", "Giza", 29.938, 30.914),
    ("بنها", "Banha", "Qalyubia", 30.466, 31.185),
    ("شبرا الخيمة", "Shubra El Kheima", "Qalyubia", 30.128, 31.242),
    ("القناطر الخيرية", "El Qanater", "Qalyubia", 30.193, 31.135),
    ("الإسكندرية", "Alexandria", "Alexandria", 31.200, 29.918),
    ("برج العرب", "Borg El Arab", "Alexandria", 30.917, 29.533),
    ("دمنهور", "Damanhur", "Beheira", 31.034, 30.468),
    ("كفر الدوار", "Kafr El Dawwar", "Beheira", 31.134, 30.130),
    ("طنطا", "Tanta", "Gharbia", 30.786, 31.000),
    ("المحلة الكبرى", "El Mahalla", "Gharbia", 30.970, 31.166),
    ("شبين الكوم", "Shibin El Kom", "Monufia", 30.552, 31.009),
    ("الزقازيق", "Zagazig", "Sharqia", 30.587, 31.502),
    ("العاشر من رمضان", "10th of Ramadan", "Sharqia", 30.296, 31.746),
    ("المنصورة", "Mansoura", "Dakahlia", 31.041, 31.378),
    ("كفر الشيخ", "Kafr El Sheikh", "Kafr El Sheikh", 31.111, 30.940),
    ("دمياط", "Damietta", "Damietta", 31.417, 31.814),
    ("بورسعيد", "Port Said", "Port Said", 31.265, 32.302),
    ("الإسماعيلية", "Ismailia", "Ismailia", 30.596, 32.272),
    ("السويس", "Suez", "Suez", 29.967, 32.550),
    ("العريش", "El Arish", "North Sinai", 31.132, 33.803),
    ("الطور", "El Tor", "South Sinai", 28.241, 33.622),
    ("شرم الشيخ", "Sharm El Sheikh", "South Sinai", 27.916, 34.330),
    ("الفيوم", "Faiyum", "Faiyum", 29.308, 30.842),
    ("بني سويف", "Beni Suef", "Beni Suef", 29.074, 31.097),
    ("المنيا", "Minya", "Minya", 28.110, 30.750),
    ("أسيوط", "Asyut", "Asyut", 27.181, 31.183),
    ("سوهاج", "Sohag", "Sohag", 26.556, 31.695),
    ("قنا", "Qena", "Qena", 26.164, 32.727),
    ("الأقصر", "Luxor", "Luxor", 25.687, 32.639),
    ("أسوان", "Aswan", "Aswan", 24.089, 32.899),
    ("الغردقة", "Hurghada", "Red Sea", 27.258, 33.812),
    ("مرسى علم", "Marsa Alam", "Red Sea", 25.068, 34.889),
    ("مرسى مطروح", "Marsa Matruh", "Matruh", 31.354, 27.237),
    ("العلمين", "El Alamein", "Matruh", 30.830, 28.955),
    ("الخارجة", "Kharga", "New Valley", 25.440, 30.546),
    ("سيوة", "Siwa", "Matruh", 29.203, 25.519),
]


def _cells() -> list[Cell]:
    seen: dict[str, Cell] = {}
    for name_ar, name_en, gov, lat, lon in _TOWNS:
        cid = cell_id(lat, lon)
        # Two towns in one cell share it; the first (the capital) names it.
        seen.setdefault(cid, Cell(cid, name_ar, name_en, gov, lat, lon))
    return list(seen.values())


CELLS: list[Cell] = _cells()
