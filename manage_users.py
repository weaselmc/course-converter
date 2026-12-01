#!/usr/bin/env python3
"""manage_users.py — manage the local user database (approved sign-in users).

Operates on a JSON file (default: ./users.json next to this script, or --file).
Each user: {"email","name","salt","hash","active"}. Passphrases are stored as
PBKDF2-HMAC-SHA256 digests (600k iterations) with a random per-user salt —
never in plain text.

Commands
--------
  add          --email E --name N            (prompts for a passphrase)
  remove       --email E
  reset        --email E                     (prompts for a new passphrase)
  activate     --email E
  deactivate   --email E
  list
  sync         [--yes]                        # push to Azure + restart the app

Examples
--------
  python manage_users.py add --email mark.buttsworth@nmtafe.wa.edu.au --name "Mark Buttsworth"
  python manage_users.py list
  python manage_users.py sync            # deploy the list to course-converter-dev
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

PBKDF2_ITERATIONS = 600_000
ALG = "sha256"

# Defaults for the `sync` command (override with env or flags).
AZ_APP = os.environ.get("CC_AZ_APP", "course-converter-dev")
AZ_RG = os.environ.get("CC_AZ_RG", "rg-cc-dev")
AZ_SUB = os.environ.get("CC_AZ_SUB", "5e8ec9dd-8e89-49a0-ad02-4c6b2982f599")
AZ_URL = (
    f"https://management.azure.com/subscriptions/{AZ_SUB}/resourceGroups/{AZ_RG}"
    f"/providers/Microsoft.Web/sites/{AZ_APP}/config/appsettings?api-version=2023-12-01"
)
SITE = os.environ.get("CC_SITE", "https://course-converter-dev.azurewebsites.net")
DEFAULT_FILE = Path(__file__).resolve().parent / "users.json"


# ── hashing (mirrors course_converter_api.userstore) ──────────────
def make_salt() -> str:
    return base64.b64encode(os.urandom(16)).decode("ascii")


def hash_passphrase(passphrase: str, salt_b64: str) -> str:
    salt = base64.b64decode(salt_b64)
    dk = hashlib.pbkdf2_hmac(ALG, passphrase.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return base64.b64encode(dk).decode("ascii")


# ── file store ────────────────────────────────────────────────────
def load(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def save(path: Path, users: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(users, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def find(users: list[dict], email: str) -> dict | None:
    e = (email or "").strip().lower()
    for u in users:
        if (u.get("email") or "").strip().lower() == e:
            return u
    return None


def prompt_passphrase(confirm: bool = True) -> str:
    import getpass

    p = getpass.getpass("Passphrase (min 4 chars): ")
    if len(p) < 4:
        print("error: passphrase too short (min 4 chars)", file=sys.stderr)
        sys.exit(2)
    if confirm:
        p2 = getpass.getpass("Confirm passphrase: ")
        if p != p2:
            print("error: passphrases did not match", file=sys.stderr)
            sys.exit(2)
    return p


# ── commands ──────────────────────────────────────────────────────
def cmd_add(args) -> None:
    users = load(args.file)
    email = args.email.strip().lower()
    if not email or "@" not in email:
        print("error: --email must be a valid email address", file=sys.stderr)
        sys.exit(2)
    if find(users, email):
        print(f"error: {email} already exists (use 'reset' to change the passphrase)", file=sys.stderr)
        sys.exit(2)
    if args.passphrase:
        passphrase = args.passphrase
    else:
        passphrase = prompt_passphrase()
    salt = make_salt()
    users.append(
        {
            "email": email,
            "name": (args.name or "").strip(),
            "salt": salt,
            "hash": hash_passphrase(passphrase, salt),
            "active": True,
        }
    )
    save(args.file, users)
    print(f"added {email} ({args.name or email}) -> {args.file}")


def cmd_remove(args) -> None:
    users = load(args.file)
    before = len(users)
    users = [u for u in users if (u.get("email") or "").strip().lower() != args.email.strip().lower()]
    if len(users) == before:
        print(f"error: {args.email} not found", file=sys.stderr)
        sys.exit(2)
    save(args.file, users)
    print(f"removed {args.email} -> {args.file}")


def cmd_reset(args) -> None:
    users = load(args.file)
    u = find(users, args.email)
    if not u:
        print(f"error: {args.email} not found", file=sys.stderr)
        sys.exit(2)
    passphrase = args.passphrase or prompt_passphrase()
    salt = make_salt()
    u["salt"] = salt
    u["hash"] = hash_passphrase(passphrase, salt)
    save(args.file, users)
    print(f"reset passphrase for {args.email} -> {args.file}")


def _set_active(args, active: bool) -> None:
    users = load(args.file)
    u = find(users, args.email)
    if not u:
        print(f"error: {args.email} not found", file=sys.stderr)
        sys.exit(2)
    u["active"] = active
    save(args.file, users)
    print(f"{'activated' if active else 'deactivated'} {args.email} -> {args.file}")


def cmd_list(_args) -> None:
    users = load(_args.file)
    if not users:
        print(f"(no users in {_args.file})")
        return
    print(f"{'EMAIL':<40} {'NAME':<24} {'ACTIVE':<8}")
    print("-" * 74)
    for u in users:
        print(f"{(u.get('email') or ''):<40} {(u.get('name') or ''):<24} {str(bool(u.get('active', True))):<8}")


def cmd_sync(args) -> None:
    users = load(args.file)
    if not users:
        print("error: no users to sync", file=sys.stderr)
        sys.exit(2)
    payload = json.dumps({"properties": {"USERS_JSON": json.dumps(users, ensure_ascii=False, separators=(",", ":"))}})
    body_path = Path(os.environ.get("TMPDIR", "/tmp")) / "cc_users_sync.json"
    body_path.write_text(payload, encoding="utf-8")

    az = os.environ.get("AZ", "az")
    print(f"pushing {len(users)} user(s) to {AZ_APP} ({AZ_RG}) ...")
    r = subprocess.run(
        [az, "rest", "--method", "patch", "--url", AZ_URL, "--body", f"@{body_path}"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        print("az rest PATCH failed:\n" + (r.stdout or "") + (r.stderr or ""), file=sys.stderr)
        sys.exit(1)
    print("USERS_JSON updated. Restarting app ...")
    r2 = subprocess.run([az, "webapp", "restart", "-n", AZ_APP, "-g", AZ_RG], capture_output=True, text=True)
    if r2.returncode != 0:
        print("restart failed:\n" + (r2.stdout or "") + (r2.stderr or ""), file=sys.stderr)
        sys.exit(1)

    print("waiting for the app to become ready ...")
    import urllib.request

    for _ in range(40):
        try:
            with urllib.request.urlopen(f"{SITE}/healthz", timeout=25) as resp:
                if b"ok" in resp.read():
                    with urllib.request.urlopen(f"{SITE}/readyz", timeout=25) as resp2:
                        if b"ready" in resp2.read():
                            print(f"site ready: {SITE}")
                            return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(15)
    print("warning: site did not report ready in time — check it manually", file=sys.stderr)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--file", type=Path, default=DEFAULT_FILE, help="user-list JSON file (default: ./users.json)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("add", help="add a user")
    s.add_argument("--email", required=True)
    s.add_argument("--name", default="")
    s.add_argument("--passphrase", default="", help="skip the prompt (use with care)")
    s.set_defaults(fn=cmd_add)

    s = sub.add_parser("remove", help="remove a user")
    s.add_argument("--email", required=True)
    s.set_defaults(fn=cmd_remove)

    s = sub.add_parser("reset", help="reset a user's passphrase")
    s.add_argument("--email", required=True)
    s.add_argument("--passphrase", default="", help="skip the prompt (use with care)")
    s.set_defaults(fn=cmd_reset)

    s = sub.add_parser("activate", help="re-enable a user")
    s.add_argument("--email", required=True)
    s.set_defaults(fn=lambda a: _set_active(a, True))

    s = sub.add_parser("deactivate", help="disable a user (keeps the record)")
    s.add_argument("--email", required=True)
    s.set_defaults(fn=lambda a: _set_active(a, False))

    s = sub.add_parser("list", help="list users")
    s.set_defaults(fn=cmd_list)

    s = sub.add_parser("sync", help="push the list to Azure app settings + restart")
    s.add_argument("--yes", action="store_true", help="reserved (acknowledgement)")
    s.set_defaults(fn=cmd_sync)

    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
