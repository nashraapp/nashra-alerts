"""Sending through Firebase Cloud Messaging (HTTP v1) to area topics. No user tokens, no positions.

Android gets a data-only message, so the app itself decides (quiet hours, the person's switches) and shows it.
iOS gets a visible alert, one per language, because it cannot run code to decide.
Without the FCM_SERVICE_ACCOUNT secret it only prints what it would send (dry run).
"""

import json
import os
import urllib.request

from .cells import topic
from .rules import Event

PROJECT_ID = os.environ.get("FCM_PROJECT_ID") or "nashra-ai"  # an unset Actions variable arrives as ""
# Messaging to push; datastore to read and clean up the rain reports people send from the app.
SCOPES = ["https://www.googleapis.com/auth/firebase.messaging", "https://www.googleapis.com/auth/datastore"]


class Push:
    def __init__(self) -> None:
        raw = os.environ.get("FCM_SERVICE_ACCOUNT", "").strip()
        self.token = None
        if raw:
            from google.auth.transport.requests import Request
            from google.oauth2 import service_account

            creds = service_account.Credentials.from_service_account_info(json.loads(raw), scopes=SCOPES)
            creds.refresh(Request())
            self.token = creds.token

    @property
    def dry_run(self) -> bool:
        return self.token is None

    def send(self, event: Event) -> bool:
        ok = True
        for message in messages(event):
            ok = self._post(message) and ok
        return ok

    def send_to_device(self, event: Event, token: str) -> bool:
        """One Android data message to one device: the app's «اختبار وصول التنبيه»."""
        return self._post({"token": token, "data": data(event), "android": {"priority": "high", "ttl": "900s"}})

    def _post(self, message: dict) -> bool:
        if self.dry_run:
            print("DRY RUN", json.dumps({"condition": message.get("condition", "device"), "kind": message.get("data", {}).get("kind")}, ensure_ascii=False))
            return True
        req = urllib.request.Request(
            f"https://fcm.googleapis.com/v1/projects/{PROJECT_ID}/messages:send",
            data=json.dumps({"message": message}).encode(),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return 200 <= resp.status < 300
        except Exception as e:  # noqa: BLE001 - one failed send is retried next run
            print(f"FCM send failed for {message.get('condition', 'a device')}: {e}")
            return False


def condition(event: Event, platform: str, lang: str | None = None) -> str:
    parts = [f"'{topic(event.cell)}' in topics", f"'{platform}' in topics"]
    if event.audience != "all":
        parts.append(f"'{event.audience}' in topics")
    if lang:
        parts.append(f"'lang_{lang}' in topics")
    return " && ".join(parts)


def data(event: Event) -> dict:
    return {
        "key": event.key,
        "kind": event.kind,
        "level": event.level,
        "cell": event.cell,
        "title_ar": event.title_ar,
        "body_ar": event.body_ar,
        "title_en": event.title_en,
        "body_en": event.body_en,
        "expires": str(event.expires),
        "source": event.source,
    }


def messages(event: Event) -> list[dict]:
    data_ = data(event)
    android = {
        "condition": condition(event, "android"),
        "data": data_,
        "android": {"priority": "high", "ttl": "3600s"},
    }
    ios = []
    for lang in ("ar", "en"):
        title = event.title_ar if lang == "ar" else event.title_en
        body = event.body_ar if lang == "ar" else event.body_en
        ios.append(
            {
                "condition": condition(event, "ios", lang),
                "data": data_,
                "apns": {
                    "headers": {
                        "apns-priority": "10" if event.level == "critical" else "5",
                        "apns-expiration": str(event.expires),
                        "apns-collapse-id": event.key[:64],
                    },
                    "payload": {
                        "aps": {
                            "alert": {"title": title, "body": body},
                            "sound": "default",
                            "interruption-level": "time-sensitive" if event.level == "critical" else "active",
                            "thread-id": event.kind,
                        }
                    },
                },
            }
        )
    return [android, *ios]
