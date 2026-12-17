"""Pre-deployment readiness check (no network, never prints secret values).

    python -m altrulist.preflight [--env-file PATH]     # exit 0 = ready, 1 = blocking problems

Checks the configuration you would deploy with (staging or production) and reports PASS / WARN /
FAIL per item. It reads the process environment (and an optional file of KEY=VALUE lines) and only
ever prints setting NAMES and yes/no results.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping
from pathlib import Path

from .common.config import load_settings

TRUE = {"1", "true", "yes"}


def _on(e: Mapping[str, str], k: str) -> bool:
    return e.get(k, "").strip().lower() in TRUE


def check(env: Mapping[str, str]) -> list[tuple[str, str, str]]:
    """Return (level, name, message) rows; level in PASS|WARN|FAIL."""
    s = load_settings(env)
    rows: list[tuple[str, str, str]] = []

    def add(ok: bool, name: str, good: str, bad: str, *, level: str = "FAIL") -> None:
        rows.append(("PASS" if ok else level, name, good if ok else bad))

    prod = s.env in ("production", "staging")
    add(prod, "ALTRULIST_ENV", f"environment is {s.env}", "set ALTRULIST_ENV=staging or production for a deployment")
    tok = env.get("ALTRULIST_ADMIN_TOKEN", "")
    add(len(tok) >= 32, "ALTRULIST_ADMIN_TOKEN", "admin token is long enough", "set a random admin token of 32+ characters")
    if _on(env, "ALTRULIST_ADMIN_REMOTE"):
        add(_on(env, "ALTRULIST_TRUST_PROXY"), "ALTRULIST_TRUST_PROXY",
            "proxy headers trusted (needed to see HTTPS and client IPs)",
            "remote admin needs ALTRULIST_TRUST_PROXY=true behind your HTTPS proxy")
        add(bool(env.get("ALTRULIST_ADMIN_ALLOWED_IPS", "").strip()), "ALTRULIST_ADMIN_ALLOWED_IPS",
            "admin restricted to listed IPs", "no IP allow-list: admin is reachable from any address with the token",
            level="WARN")
    add(bool(s.wp_webhook_secret), "WP_WEBHOOK_SECRET", "webhook secret is set", "no webhook secret: WordPress change events will be rejected",
        level="WARN")
    add(bool(env.get("ACCOUNT_TOKEN_SECRET", "")) or not _on(env, "ALTRULIST_ACCOUNTS"), "ACCOUNT_TOKEN_SECRET",
        "account token secret set (or accounts off)", "accounts are on without ACCOUNT_TOKEN_SECRET: tokens die on restart")
    if s.env == "production":
        add(not _on(env, "ALTRULIST_DEV_ACCOUNTS"), "ALTRULIST_DEV_ACCOUNTS", "dev sign-in is off",
            "dev sign-in must be off in production")
        add(not Path(".env").exists(), ".env", "no local .env present (secrets come from the secret manager)",
            "a .env file exists here; production ignores it, but remove it from the image/host", level="WARN")
    paid = s.allow_paid_api_calls
    if paid:
        add(bool(s.anthropic_api_key), "ANTHROPIC_API_KEY", "key present (value not shown)", "paid calls enabled but no key")
        add(s.anthropic_daily_usd_budget > 0 and s.anthropic_price_input_per_mtok_usd > 0,
            "ANTHROPIC budgets", "daily budget and prices are set", "set a daily USD budget and per-MTok prices")
    else:
        rows.append(("PASS", "ALTRULIST_ALLOW_PAID_API_CALLS", "paid API calls are off (Truly uses the mock AI)"))
    rows.append(("PASS" if not s.live_integrations else "WARN", "ALTRULIST_LIVE_INTEGRATIONS",
                 "live integrations off" if not s.live_integrations else
                 "live integrations on: read-only WordPress sync and research are permitted"))
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m altrulist.preflight")
    ap.add_argument("--env-file", type=Path, default=None)
    args = ap.parse_args(argv)
    env: dict[str, str] = dict(os.environ)
    if args.env_file:
        for line in args.env_file.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, _, v = line.partition("=")
                env.setdefault(k.strip(), v.strip().strip("\"'"))
    rows = check(env)
    for level, name, msg in rows:
        print(f"{level:<5} {name}: {msg}")
    fails = [r for r in rows if r[0] == "FAIL"]
    print(f"\n{len(fails)} blocking problem(s), {sum(1 for r in rows if r[0] == 'WARN')} warning(s).")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
