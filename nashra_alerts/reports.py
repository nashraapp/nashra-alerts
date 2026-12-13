"""Rain reports people send from the app («بتمطر عندي»), read from Firestore with the service account.

Each report holds only an area cell, a random install id and the phone's clock; the window uses Firestore's own
receipt time (createTime), so a wrong phone clock can't move a report into it.
"""

import json
import urllib.request
from datetime import datetime, timezone

from .push import PROJECT_ID

DOCS = f"https://firestore.googleapis.com/v1/projects/{PROJECT_ID}/databases/(default)/documents"
KEEP = 24 * 3600


def _call(token: str, url: str, body: dict | None = None, method: str = "POST") -> list | dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else {}


def _query(token: str, op: str, since: int, limit: int, collection: str = "rain_reports") -> list[dict]:
    when = datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = _call(
        token,
        f"{DOCS}:runQuery",
        {
            "structuredQuery": {
                "from": [{"collectionId": collection}],
                "where": {
                    "fieldFilter": {"field": {"fieldPath": "createdAt"}, "op": op, "value": {"timestampValue": when}}
                },
                "limit": limit,
            }
        },
    )
    return [r["document"] for r in rows if "document" in r]


def recent(token: str, now: int) -> list[dict]:
    """Reports received in the last 30 minutes: [{cell, install, at}]."""
    out = []
    for doc in _query(token, "GREATER_THAN_OR_EQUAL", now - 30 * 60, 1000):
        f = doc["fields"]
        at = int(datetime.fromisoformat(doc["createTime"].replace("Z", "+00:00")).timestamp())
        out.append({"cell": f["cell"]["stringValue"], "install": f["install"]["stringValue"], "at": at})
    return out


def clean(token: str, now: int) -> int:
    """Deletes reports older than a day; raw reports are not kept longer."""
    old = _query(token, "LESS_THAN", now - KEEP, 200)
    for doc in old:
        _call(token, f"https://firestore.googleapis.com/v1/{doc['name']}", method="DELETE")
    return len(old)


def take_push_tests(token: str, now: int) -> list[dict]:
    """Test-push requests from the last 15 minutes, deleted as they are read so each is sent once and no device
    token is kept: [{token, lang}]. Older ones are dropped unsent."""
    out = []
    for doc in _query(token, "LESS_THAN", now + 600, 100, "push_tests"):
        f = doc["fields"]
        at = int(datetime.fromisoformat(doc["createTime"].replace("Z", "+00:00")).timestamp())
        _call(token, f"https://firestore.googleapis.com/v1/{doc['name']}", method="DELETE")
        if now - at <= 15 * 60:
            out.append({"token": f["token"]["stringValue"], "lang": f.get("lang", {}).get("stringValue", "ar")})
    return out
