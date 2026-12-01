"""Manage Mailgun sandbox *authorized recipients* — i.e. who can receive sign-in codes.

Free Mailgun (sandbox) can only deliver to a limited set of recipients (5 on the
free tier). Each must be added here AND activate themselves (click the link in
the activation email Mailgun sends them) before they can actually receive a code.

Endpoints used (api.mailgun.net, basic auth api:<MAILGUN_KEY>):
  list   GET    /v5/sandbox/auth_recipients
  add    POST   /v5/sandbox/auth_recipients?email=<addr>
  remove DELETE /v5/sandbox/auth_recipients/<addr>
"""
from __future__ import annotations

import base64
import json
import urllib.parse
import urllib.request
import urllib.error

from .config import settings


def _auth_header() -> str:
    return "Basic " + base64.b64encode(f"api:{settings.mailgun_key}".encode()).decode("ascii")


def _base() -> str:
    return "https://api.mailgun.net/v5/sandbox/auth_recipients"


def _call(method: str, url: str) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": _auth_header()}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8", "replace")
            return {"ok": resp.status < 400, "status": resp.status, "body": body}
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code, "body": e.read().decode("utf-8", "replace")}
    except Exception as exc:  # noqa: BLE001 — surface a clean error to the caller
        return {"ok": False, "status": 0, "body": f"{type(exc).__name__}: {exc}"}


def _parse(body: str) -> dict:
    try:
        data = json.loads(body) if body else {}
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def list_recipients() -> dict:
    r = _call("GET", _base())
    data = _parse(r.get("body", ""))
    return {
        "ok": r["ok"],
        "limit": data.get("limit"),
        "recipients": data.get("recipients", []),
        "raw": r.get("body") if not r["ok"] else None,
    }


def add_recipient(email: str) -> dict:
    r = _call("POST", _base() + "?" + urllib.parse.urlencode({"email": email}))
    data = _parse(r.get("body", ""))
    return {"ok": r["ok"], "recipient": data.get("recipient"), "raw": r.get("body") if not r["ok"] else None}


def remove_recipient(email: str) -> dict:
    url = _base() + "/" + urllib.parse.quote(email, safe="")
    r = _call("DELETE", url)
    data = _parse(r.get("body", ""))
    return {"ok": r["ok"], "message": data.get("message"), "raw": r.get("body") if not r["ok"] else None}
