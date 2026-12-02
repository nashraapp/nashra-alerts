import unittest

from nashra_alerts.cells import CELLS, cell_id
from nashra_alerts.push import condition, messages
from nashra_alerts.rules import (
    Event,
    point_in_polygon,
    quake_events,
    quake_level,
    warning_events,
    weather_events,
)

H = 3600
NOW = 1_800_000_000 - (1_800_000_000 % H) + 600  # ten minutes into an hour
CELL = next(c for c in CELLS if c.governorate == "Qalyubia")


def hour(i, **values):
    base = {
        "precipitation": 0.0,
        "precipitation_probability": 0,
        "weather_code": 1,
        "cloud_cover": 20,
        "wind_speed_10m": 10,
        "wind_gusts_10m": 15,
        "apparent_temperature": 22,
        "dust": 10,
        "us_aqi": 40,
    }
    return {"t": NOW - 600 + i * H, **base, **values}


def kinds(events):
    return sorted(e.kind for e in events)


class CellTest(unittest.TestCase):
    def test_owner_village_is_in_a_watched_cell(self):
        # The 05:35 rain was at 30.226, 31.127 (Qalyubia).
        self.assertEqual("120_124", cell_id(30.226, 31.127))
        self.assertIn("120_124", {c.id for c in CELLS})

    def test_cells_are_unique(self):
        ids = [c.id for c in CELLS]
        self.assertEqual(len(ids), len(set(ids)))


class WeatherTest(unittest.TestCase):
    def test_when_says_now_or_the_hours(self):
        from nashra_alerts.rules import when

        now_ar, now_en = when([hour(0), hour(1)], NOW)
        self.assertTrue(now_ar.startswith("دلوقتي ولحد ") and now_en.startswith("now until "))
        later_ar, later_en = when([hour(2), hour(4)], NOW)
        self.assertTrue(later_ar.startswith("من ") and later_en.startswith("from "))
        # 1_800_000_000 is 2027-01-15 08:00 UTC = 10 AM in Cairo; rows 2..4 cover 12 PM to 3 PM.
        self.assertEqual("from 12 PM to 3 PM", later_en)

    def test_calm_day_has_no_events(self):
        self.assertEqual([], weather_events(CELL, [hour(i) for i in range(12)], NOW))

    def test_rain_within_two_hours_is_announced_once(self):
        hours = [hour(0), hour(1, precipitation=0.5, precipitation_probability=70), hour(2, precipitation=0.6, precipitation_probability=80)]
        events = weather_events(CELL, hours, NOW)
        self.assertEqual(["rain"], kinds(events))
        self.assertEqual("alert", events[0].level)
        # The same episode an hour later keeps its key: the server never pushes it twice.
        later = weather_events(CELL, hours, NOW + 10 * 60)
        self.assertEqual(events[0].key, later[0].key)

    def test_two_models_agreeing_on_light_rain_is_announced(self):
        hours = [hour(0), hour(1, precipitation=0.1, precipitation_probability=30, rain_models=[0.4, 0.3, 0.0])]
        self.assertEqual(["rain"], kinds(weather_events(CELL, hours, NOW)))

    def test_one_model_alone_is_quiet(self):
        hours = [hour(1, precipitation=0.1, precipitation_probability=30, rain_models=[0.0, 0.8, 0.0])]
        self.assertEqual([], weather_events(CELL, hours, NOW))

    def test_two_models_agreeing_on_two_mm_is_heavy(self):
        hours = [hour(1, precipitation=0.5, rain_models=[2.5, 3.0, 0.2])]
        self.assertEqual(["heavy_rain"], kinds(weather_events(CELL, hours, NOW)))

    def test_unlikely_rain_or_cloud_alone_is_quiet(self):
        hours = [hour(0, cloud_cover=100, precipitation=0.5, precipitation_probability=40)]
        self.assertEqual([], weather_events(CELL, hours, NOW))

    def test_heavy_rain_now_is_critical(self):
        events = weather_events(CELL, [hour(0, precipitation=12, precipitation_probability=90)], NOW)
        self.assertEqual(["heavy_rain"], kinds(events))
        self.assertEqual("critical", events[0].level)

    def test_thunder_code_97_counts(self):
        events = weather_events(CELL, [hour(0), hour(2, weather_code=97)], NOW)
        self.assertEqual(["thunder"], kinds(events))
        self.assertEqual("alert", events[0].level)

    def test_dusty_wind_replaces_plain_wind_and_sensitive_dust(self):
        events = weather_events(CELL, [hour(1, dust=200, wind_gusts_10m=55)], NOW)
        self.assertEqual(["dusty_wind"], kinds(events))

    def test_sensitive_dust_goes_only_to_the_sensitive_audience(self):
        events = weather_events(CELL, [hour(1, dust=90)], NOW)
        self.assertEqual(["dust_sensitive"], kinds(events))
        self.assertEqual("dust_sensitive", events[0].audience)

    def test_heat_needs_two_hours(self):
        self.assertEqual([], weather_events(CELL, [hour(1, apparent_temperature=41), hour(2)], NOW))
        events = weather_events(CELL, [hour(1, apparent_temperature=41), hour(2, apparent_temperature=42)], NOW)
        self.assertEqual(["heat"], kinds(events))

    def test_missing_values_never_trigger(self):
        self.assertEqual([], weather_events(CELL, [hour(0, precipitation=None, dust=None, wind_gusts_10m=None)], NOW))


class QuakeTest(unittest.TestCase):
    def test_levels(self):
        self.assertEqual("alert", quake_level(4.2, 80))
        self.assertIsNone(quake_level(4.2, 150))
        self.assertEqual("alert", quake_level(5.1, 250))
        self.assertEqual("critical", quake_level(5.6, 90))
        self.assertIsNone(quake_level(3.9, 10))

    def test_old_quakes_are_ignored(self):
        q = {"id": "emsc:1", "source": "EMSC", "time": "x", "mag": 5.8, "lat": CELL.lat, "lon": CELL.lon}
        self.assertTrue(quake_events([CELL], [q], NOW, lambda _: NOW - 50 * 60))
        self.assertFalse(quake_events([CELL], [q], NOW, lambda _: NOW - 70 * 60))


class WarningTest(unittest.TestCase):
    def warning(self, **over):
        w = {
            "id": "ema:1", "status": "Actual", "scope": "Public", "msg_type": "Alert", "expires": "x",
            "event": "أمطار", "severity": "Severe", "urgency": "Expected", "certainty": "Likely",
            "headline": "أمطار رعدية على القليوبية", "areas": [{"desc": "محافظة القليوبية", "polygons": []}],
        }
        return {**w, **over}

    def test_named_governorate_reaches_its_cells(self):
        events = warning_events([self.warning()], CELLS, NOW, lambda _: NOW + H)
        self.assertTrue(events)
        self.assertTrue(all(e.kind == "official" and e.level == "critical" for e in events))
        self.assertIn(CELL.id, {e.cell for e in events})

    def test_polygon_match(self):
        square = [(CELL.lat - 0.1, CELL.lon - 0.1), (CELL.lat - 0.1, CELL.lon + 0.1), (CELL.lat + 0.1, CELL.lon + 0.1), (CELL.lat + 0.1, CELL.lon - 0.1)]
        self.assertTrue(point_in_polygon(CELL.lat, CELL.lon, square))
        w = self.warning(areas=[{"desc": "", "polygons": [square]}])
        self.assertEqual([CELL.id], [e.cell for e in warning_events([w], CELLS, NOW, lambda _: NOW + H)])

    def test_tests_cancellations_and_expired_are_skipped(self):
        for w in (self.warning(status="Exercise"), self.warning(msg_type="Cancel")):
            self.assertEqual([], warning_events([w], CELLS, NOW, lambda _: NOW + H))
        self.assertEqual([], warning_events([self.warning()], CELLS, NOW, lambda _: NOW - 1))


class PushTest(unittest.TestCase):
    def test_android_data_and_ios_alert_per_language(self):
        e = Event("k", "120_124", "rain", "alert", "ع", "ب", "T", "B", NOW + H, "Open-Meteo")
        msgs = messages(e)
        self.assertEqual(3, len(msgs))
        self.assertNotIn("apns", msgs[0])
        self.assertEqual("'area_120_124' in topics && 'android' in topics", msgs[0]["condition"])
        self.assertEqual("ع", msgs[1]["apns"]["payload"]["aps"]["alert"]["title"])

    def test_sensitive_audience_in_condition(self):
        e = Event("k", "120_124", "dust_sensitive", "alert", "", "", "", "", NOW, "x", audience="dust_sensitive")
        self.assertIn("'dust_sensitive' in topics", condition(e, "android"))


if __name__ == "__main__":
    unittest.main()


class EpisodeTest(unittest.TestCase):
    def test_rain_moving_hour_to_hour_is_one_episode_but_quakes_are_not(self):
        from nashra_alerts.main import episode

        rain = [Event(f"rain:120_124:{t}", "120_124", "rain", "alert", "ع", "ب", "T", "B", NOW, "x") for t in (1, 2)]
        self.assertEqual(episode(rain[0]), episode(rain[1]))
        quake = Event("quake:1:120_124", "120_124", "earthquake", "alert", "ع", "ب", "T", "B", NOW, "x")
        self.assertEqual("", episode(quake))


class CrowdTest(unittest.TestCase):
    def test_three_installs_in_fifteen_minutes_make_one_info_rain_alert(self):
        from nashra_alerts.rules import crowd_events

        r = [{"cell": "120_124", "install": i, "at": NOW - 60} for i in ("a", "b", "c", "a")]
        events = crowd_events(r, NOW)
        self.assertEqual([("rain", "info", "community_reports")], [(e.kind, e.level, e.source) for e in events])

    def test_two_installs_or_old_reports_stay_quiet(self):
        from nashra_alerts.rules import crowd_events

        two = [{"cell": "120_124", "install": i, "at": NOW - 60} for i in ("a", "b", "b")]
        old = [{"cell": "120_124", "install": i, "at": NOW - 20 * 60} for i in ("a", "b", "c")]
        self.assertEqual([], crowd_events(two, NOW))
        self.assertEqual([], crowd_events(old, NOW))
