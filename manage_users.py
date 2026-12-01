#!/usr/bin/env python3
"""Admin tool for the optional approved-email allow-list.

The primary login gate is the domain restriction (@nmtafe.wa.edu.au) + a
one-time magic code. By default ANY address in that domain may sign in (they
still must receive the code). If you want to restrict it to specific people,
use this tool to build an allow-list, then `sync` it to the app setting
USERS_JSON.

Examples
--------
    python manage_users.py list
    python manage_users.py add mark.buttsworth@nmtafe.wa.edu.au
    python manage_users.py remove someone@nmtafe.wa.edu.au
    python manage_users.py sync
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

def main(argv: list[str]) -> int:
    if len(argv) < 1 or argv[0] in {"-h", "--help", "help"}:
        print(__doc__)
        return 0
    cmd = argv[0]

    if cmd == "list":
        if os.environ.get("USERS_JSON"):
            try:
                data = json.loads(os.environ["USERS_JSON"])
                emails = [e if isinstance(e, str) else e.get("email") for e in data]
                print(f"allow-list active — {len(emails)} email(s):")
                for e in sorted(e for e in emails if e):
                    print(f"  {e}")
            except json.JSONDecodeError:
                print("USERS_JSON is set but is not valid JSON.")
        else:
            print("no allow-list configured — any @nmtafe.wa.edu.au address may sign in "
                  "(after receiving the magic code).")
        return 0

    # For add/remove we work on a temp JSON list and write USERS_JSON to the env
    # (or a file) at the end. In a normal run the operator copies it to Azure.
    path = argv[1] if len(argv) > 1 else os.path.join(tempfile.gettempdir(), "cc_users.json")
    if cmd in {"add", "remove"}:
        if len(argv) < 2:
            print(f"usage: manage_users.py {cmd} <email> [json-file]")
            return 2
        email = argv[1].strip().lower()
        data: list = []
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        emails = [e if isinstance(e, str) else e.get("email") for e in data]
        if cmd == "add":
            if email in [e.lower() for e in emails if e]:
                print(f"{email} already in the list.")
            else:
                data.append(email)
                print(f"added {email}")
        else:  # remove
            new = [e for e in data if (e if isinstance(e, str) else e.get("email")) != email]
            print(f"removed {email}" if len(new) < len(data) else f"{email} was not in the list.")
            data = new
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        print(f"json: {path}")
        print(f"to apply on Azure: az rest PATCH .../config/appsettings --body '{{\"properties\":{{\"USERS_JSON\":{json.dumps(json.dumps(data))}}}}}'")
        return 0

    if cmd == "sync":
        # push a local json file (or USERS_JSON env) to Azure app settings
        path = argv[1] if len(argv) > 1 else os.path.join(tempfile.gettempdir(), "cc_users.json")
        raw = os.environ.get("USERS_JSON")
        if not raw and os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                raw = f.read()
        if not raw:
            print("nothing to sync (set USERS_JSON or provide a json file).")
            return 2
        body = {"properties": {"USERS_JSON": raw.strip()}}
        out = os.path.join(tempfile.gettempdir(), "cc_users_sync.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(body, f)
        print(f"az rest --method patch \\\n  --url https://management.azure.com/subscriptions/<SUB>/resourceGroups/rg-cc-dev/providers/Microsoft.Web/sites/course-converter-dev/config/appsettings \\\n  --body @{out} \\\n  && az webapp restart -n course-converter-dev -g rg-cc-dev")
        return 0

    print(f"unknown command: {cmd}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
