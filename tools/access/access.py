#!/usr/bin/env python3
"""Manage who can sign in to the family archive.

The archive sits behind Cloudflare Access. Its policy includes one Access Group
(default name: family-archive-users), and that group's email rules are the
allowlist. This tool reads and edits only the email rules in that group. It
never touches the policy, the application, or any other rule in the group.

    access.py list
    access.py check  someone@example.com
    access.py add    someone@example.com            # dry run: shows the change
    access.py add    someone@example.com --yes      # applies it
    access.py remove someone@example.com --yes

Configuration (environment variables, all optional except the token):
    CLOUDFLARE_API_TOKEN   API token with "Access: Organizations, Identity
                           Providers, and Groups: Edit" on the one account.
                           In a Claude cloud session the network proxy injects
                           the real token, so this may be left unset there.
    CF_ACCOUNT_ID          Cloudflare account ID. Discovered automatically when
                           the token can see exactly one account.
    CF_ACCESS_GROUP        Group name or ID. Default: family-archive-users.
    CF_API_BASE            Override the API base URL (used by the tests).

Every change Cloudflare accepts is recorded in the account's audit log
(dashboard: Manage Account > Audit Log), so this tool keeps no log of its own:
the repository is public and must never hold the allowlist.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

API_BASE = os.environ.get("CF_API_BASE", "https://api.cloudflare.com/client/v4").rstrip("/")
DEFAULT_GROUP = "family-archive-users"
# Deliberately strict: one address, no display names, no wildcards, no domains.
EMAIL_RE = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)+$")


class CloudflareError(RuntimeError):
    pass


class Refused(RuntimeError):
    """A request the tool will not carry out."""


def api(method: str, path: str, body: dict | None = None) -> dict:
    # In a cloud session the proxy swaps this placeholder for the stored token.
    token = os.environ.get("CLOUDFLARE_API_TOKEN") or "proxy-injected"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API_BASE + path,
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.load(resp)
    except urllib.error.HTTPError as e:
        try:
            payload = json.load(e)
        except Exception:
            raise CloudflareError(f"{method} {path}: HTTP {e.code}") from None
    except urllib.error.URLError as e:
        # Must not fall through as a traceback: exit code 1 means "not on the list".
        raise CloudflareError(f"{method} {path}: could not reach Cloudflare ({e.reason})") from None
    if not payload.get("success"):
        msgs = "; ".join(f"{x.get('code')}: {x.get('message')}" for x in payload.get("errors", []))
        raise CloudflareError(f"{method} {path}: {msgs or 'request failed'}")
    return payload


def account_id() -> str:
    acct = os.environ.get("CF_ACCOUNT_ID")
    if acct:
        return acct
    accounts = api("GET", "/accounts?per_page=50")["result"]
    if len(accounts) != 1:
        names = ", ".join(a.get("name", a["id"]) for a in accounts) or "none"
        raise CloudflareError(f"set CF_ACCOUNT_ID: the token sees {len(accounts)} accounts ({names})")
    return accounts[0]["id"]


def find_group(acct: str) -> dict:
    wanted = os.environ.get("CF_ACCESS_GROUP", DEFAULT_GROUP)
    groups = api("GET", f"/accounts/{acct}/access/groups?per_page=100")["result"]
    matches = [g for g in groups if g["id"] == wanted or g["name"] == wanted]
    if len(matches) != 1:
        raise CloudflareError(f"expected exactly one Access Group named or with ID {wanted!r}, found {len(matches)}")
    return matches[0]


def emails_in(group: dict) -> list[str]:
    return sorted(r["email"]["email"].lower() for r in group.get("include", []) if "email" in r)


def normalise(email: str) -> str:
    email = email.strip().lower()
    if not EMAIL_RE.match(email):
        raise Refused(f"{email!r} is not a single plain email address")
    return email


def write_group(acct: str, group: dict, include: list[dict]) -> dict:
    # PUT replaces the group, so send every field back unchanged except include.
    body = {"name": group["name"], "include": include}
    for key in ("exclude", "require", "is_default"):
        if group.get(key):
            body[key] = group[key]
    return api("PUT", f"/accounts/{acct}/access/groups/{group['id']}", body)["result"]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Manage the family archive's Cloudflare Access allowlist.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="show every allowed address")
    for name in ("check", "add", "remove"):
        sp = sub.add_parser(name)
        sp.add_argument("email")
        if name != "check":
            sp.add_argument("--yes", action="store_true", help="apply the change (default is a dry run)")
    args = p.parse_args(argv)

    try:
        acct = account_id()
        group = find_group(acct)
        current = emails_in(group)

        if args.cmd == "list":
            print(f"{group['name']}: {len(current)} address(es)")
            for e in current:
                print(f"  {e}")
            return 0

        email = normalise(args.email)

        if args.cmd == "check":
            print(f"{email}: {'ALLOWED' if email in current else 'NOT on the allowlist'}")
            return 0 if email in current else 1

        include = group.get("include", [])
        if args.cmd == "add":
            if email in current:
                print(f"no change: {email} is already allowed")
                return 0
            new_include = include + [{"email": {"email": email}}]
            change = f"ADD {email}"
        else:
            if email not in current:
                print(f"no change: {email} is not on the allowlist")
                return 0
            if len(current) == 1:
                raise Refused("refusing to remove the last address; that would lock everyone out")
            new_include = [r for r in include if not ("email" in r and r["email"]["email"].lower() == email)]
            change = f"REMOVE {email}"

        print(f"group: {group['name']} ({len(current)} address(es) now)")
        print(f"change: {change}")
        if not args.yes:
            print("dry run: nothing changed. Re-run with --yes to apply.")
            return 0

        updated = write_group(acct, group, new_include)
        after = emails_in(updated)
        ok = (email in after) == (args.cmd == "add")
        print(f"{'applied' if ok else 'WARNING: Cloudflare returned an unexpected list'}: {len(after)} address(es) now")
        return 0 if ok else 2
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 4
    except CloudflareError as e:
        print(f"cloudflare error: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
