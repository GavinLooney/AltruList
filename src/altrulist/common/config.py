"""Environment-driven settings. Secrets come from the environment or a local, git-ignored .env.

Every risky capability defaults to OFF. Secret values are never included in
repr()/str() output so they cannot leak into logs.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

_TRUE = {"1", "true", "yes", "on"}


def _flag(env: Mapping[str, str], name: str) -> bool:
    return env.get(name, "").strip().lower() in _TRUE


def _float(env: Mapping[str, str], name: str, default: float = 0.0) -> float:
    try:
        return max(0.0, float(env.get(name, "") or default))
    except ValueError:
        return default


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    try:
        return max(0, int(env.get(name, "") or default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    env: str = "development"
    live_integrations: bool = False
    allow_paid_api_calls: bool = False
    outbound_email_enabled: bool = False
    emergency_shutdown: bool = False
    daily_email_limit: int = 0

    anthropic_api_key: str = field(default="", repr=False)
    anthropic_model: str = ""
    # Spend controls. All default to 0 = "nothing authorized": a budget must be set explicitly.
    anthropic_max_output_tokens: int = 300
    anthropic_daily_token_budget: int = 0
    anthropic_daily_usd_budget: float = 0.0
    anthropic_price_input_per_mtok_usd: float = 0.0
    anthropic_price_output_per_mtok_usd: float = 0.0
    truly_max_llm_calls_per_session: int = 10
    # Approved sender identity (Chris Looney's designated business account). Letitia has no
    # email identity of her own; replies must return to this inbox.
    sender_name: str = ""
    sender_email: str = ""
    sender_signature: str = ""
    wordpress_base_url: str = ""
    wordpress_api_user: str = ""
    wordpress_api_app_password: str = field(default="", repr=False)
    stripe_secret_key: str = field(default="", repr=False)
    stripe_webhook_secret: str = field(default="", repr=False)
    admin_session_secret: str = field(default="", repr=False)

    @property
    def is_production(self) -> bool:
        return self.env == "production"


def parse_dotenv(text: str) -> dict[str, str]:
    """Minimal .env parser: KEY=VALUE lines, # comments, optional matching quotes."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip().removeprefix("export ").strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            out[key] = value
    return out


def _read_dotenv(path: str | os.PathLike[str]) -> dict[str, str]:
    try:
        with open(path, encoding="utf-8") as fh:
            return parse_dotenv(fh.read())
    except OSError:
        return {}


def load_settings(
    env: Mapping[str, str] | None = None,
    dotenv_path: str | os.PathLike[str] | None = ".env",
) -> Settings:
    """Build Settings.

    With ``env=None`` the real environment is used, layered over a local ``.env`` file
    (real environment variables always win). The ``.env`` file is ignored when
    ALTRULIST_ENV=production, where secrets must come from the secret manager. Passing an
    explicit ``env`` mapping (tests) never reads any file.
    """
    if env is None:
        e: Mapping[str, str] = dict(os.environ)
        if dotenv_path is not None and e.get("ALTRULIST_ENV", "").lower() != "production":
            file_values = _read_dotenv(dotenv_path)
            if file_values.get("ALTRULIST_ENV", "").lower() != "production":
                e = {**file_values, **e}
    else:
        e = env
    return Settings(
        env=e.get("ALTRULIST_ENV", "development").strip().lower() or "development",
        live_integrations=_flag(e, "ALTRULIST_LIVE_INTEGRATIONS"),
        allow_paid_api_calls=_flag(e, "ALTRULIST_ALLOW_PAID_API_CALLS"),
        outbound_email_enabled=_flag(e, "ALTRULIST_OUTBOUND_EMAIL_ENABLED"),
        emergency_shutdown=_flag(e, "ALTRULIST_EMERGENCY_SHUTDOWN"),
        daily_email_limit=_int(e, "ALTRULIST_DAILY_EMAIL_LIMIT", 0),
        anthropic_api_key=e.get("ANTHROPIC_API_KEY", ""),
        anthropic_model=e.get("ANTHROPIC_MODEL", ""),
        anthropic_max_output_tokens=_int(e, "ANTHROPIC_MAX_OUTPUT_TOKENS", 300),
        anthropic_daily_token_budget=_int(e, "ANTHROPIC_DAILY_TOKEN_BUDGET", 0),
        anthropic_daily_usd_budget=_float(e, "ANTHROPIC_DAILY_USD_BUDGET"),
        anthropic_price_input_per_mtok_usd=_float(e, "ANTHROPIC_PRICE_INPUT_PER_MTOK_USD"),
        anthropic_price_output_per_mtok_usd=_float(e, "ANTHROPIC_PRICE_OUTPUT_PER_MTOK_USD"),
        truly_max_llm_calls_per_session=_int(e, "TRULY_MAX_LLM_CALLS_PER_SESSION", 10),
        sender_name=e.get("OUTREACH_SENDER_NAME", ""),
        sender_email=e.get("OUTREACH_SENDER_EMAIL", ""),
        sender_signature=e.get("OUTREACH_SENDER_SIGNATURE", ""),
        wordpress_base_url=e.get("WORDPRESS_BASE_URL", ""),
        wordpress_api_user=e.get("WORDPRESS_API_USER", ""),
        wordpress_api_app_password=e.get("WORDPRESS_API_APP_PASSWORD", ""),
        stripe_secret_key=e.get("STRIPE_SECRET_KEY", ""),
        stripe_webhook_secret=e.get("STRIPE_WEBHOOK_SECRET", ""),
        admin_session_secret=e.get("ADMIN_SESSION_SECRET", ""),
    )
