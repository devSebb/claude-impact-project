"""Only the local data API can turn an approved vol_ref into a contact route."""
from __future__ import annotations

import json
import os
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

BASE = os.environ.get("QWELL_DATA_API", "http://127.0.0.1:8788").rstrip("/")


class DataApiUnavailable(RuntimeError):
    pass


def _call(path, body=None):
    req = Request(BASE + path, data=None if body is None else json.dumps(body).encode(),
                  headers={"Content-Type": "application/json"})
    try:
        try:
            response = urlopen(req, timeout=8)
        except HTTPError as exc:
            response = exc
        with response:
            data = json.load(response)
            if not isinstance(data, dict) or response.code >= 500:
                raise DataApiUnavailable("held, data API down")
            return response.code, data
    except (OSError, ValueError) as exc:
        raise DataApiUnavailable("held, data API down") from exc


def vol_ref_for(system: str, external_id: str) -> str | None:
    _, data = _call(f"/people/{quote(system, safe='')}/{quote(external_id, safe='')}")
    return data.get("vol_ref")


def people():
    """Index intake's deduplicated signup groups without transferring addresses."""
    _, data = _call("/volunteers")
    return {sid: p for p in data["volunteers"] for sid in p["source_refs"]}


def contact_check(vol_ref: str, purpose: str) -> dict:
    try:
        code, data = _call(f"/volunteers/{vol_ref}/contact-check?" + urlencode({"purpose": purpose}))
        if code == 200 and data.get("decision"):
            return data
        return {"decision": "hold_for_person", "hold": [data.get("error", "unknown volunteer")]}
    except DataApiUnavailable:
        return {"decision": "hold_for_person", "hold": ["data API unreachable"]}


def reasons(decision):
    return ", ".join(decision.get("blocked", []) + decision.get("hold", [])) or decision["decision"]


def intake(fields):
    return _call("/intake", fields)


def send_approved(vol_ref, purpose, subject, body, approved_by, related_id=None, channel=None) -> tuple[int, dict]:
    return _call("/outbox/approved", dict(vol_ref=vol_ref, purpose=purpose, subject=subject,
                                         body=body, approved_by=approved_by, related_id=related_id, channel=channel))


def agent_context(vol_ref: str) -> dict:
    return _call(f"/volunteers/{vol_ref}/agent-context")[1]
