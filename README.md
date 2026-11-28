# nashra-alerts

Area hazard alerts for the Nashra (نشرة) weather app: every five minutes a GitHub Actions run reads trusted
sources, applies fixed rules and pushes new hazards through Firebase Cloud Messaging to **area topics**.

- **Sources:** the Egyptian Meteorological Authority's official CAP warnings (WMO Alert Hub), Open-Meteo forecasts
  with CAMS dust, and EMSC earthquake reports (USGS as a fallback).
- **Areas:** a quarter-degree grid (about 25 km) around Egypt's towns (`nashra_alerts/cells.py`). The app works out
  its own cell from its saved place and subscribes to `area_<cell>`; no position or token ever reaches this repo.
- **Rules:** `nashra_alerts/rules.py`, tested in `tests/`. Levels: info, alert, critical. The thresholds are
  Nashra's, not the Authority's.
- **Delivery:** Android gets data messages and the app applies quiet hours and the person's switches; iOS gets a
  visible alert per language.

What it does not promise: every short shower (forecasts are hourly), exact delivery time (scheduled runs can be
late), earthquake early warning (quakes are reported after they happen), or sounding through Do Not Disturb.

## Setup

1. Firebase console → Project settings → Service accounts → Generate new private key (project `nashra-ai`).
2. This repo → Settings → Secrets and variables → Actions → New repository secret `FCM_SERVICE_ACCOUNT`, paste the
   whole JSON. Without it, runs are a dry run that only logs what would be sent.

State (the hourly forecast, keys already sent, source health) is kept in `state.json` on the `state` branch.

Data: EMA CAP (public domain), Open-Meteo (CC BY 4.0), CAMS via Open-Meteo, EMSC (CC BY 4.0), USGS (public domain).
