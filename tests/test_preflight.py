from altrulist.preflight import check


def levels(env):
    return {n: lv for lv, n, _ in check(env)}


def test_bare_dev_environment_fails_for_deployment():
    lv = levels({})
    assert lv["ALTRULIST_ENV"] == "FAIL" and lv["ALTRULIST_ADMIN_TOKEN"] == "FAIL"


def test_ready_production_config_passes_and_never_echoes_secrets():
    env = {"ALTRULIST_ENV": "production", "ALTRULIST_ADMIN_TOKEN": "a" * 40, "WP_WEBHOOK_SECRET": "w" * 20,
           "ALTRULIST_ADMIN_REMOTE": "true", "ALTRULIST_TRUST_PROXY": "true", "ALTRULIST_ADMIN_ALLOWED_IPS": "198.51.100.7",
           "ALTRULIST_ALLOW_PAID_API_CALLS": "true", "ALTRULIST_LIVE_INTEGRATIONS": "true",
           "ANTHROPIC_API_KEY": "sk-ant-SECRETVALUE", "ANTHROPIC_DAILY_USD_BUDGET": "5",
           "ANTHROPIC_PRICE_INPUT_PER_MTOK_USD": "0.1"}
    rows = check(env)
    assert not [r for r in rows if r[0] == "FAIL"]
    assert "SECRETVALUE" not in repr(rows) and "a" * 40 not in repr(rows)


def test_remote_admin_and_paid_api_problems_detected():
    lv = levels({"ALTRULIST_ENV": "production", "ALTRULIST_ADMIN_TOKEN": "x" * 40, "ALTRULIST_ADMIN_REMOTE": "true",
                 "ALTRULIST_ALLOW_PAID_API_CALLS": "true", "ALTRULIST_DEV_ACCOUNTS": "true"})
    assert lv["ALTRULIST_TRUST_PROXY"] == "FAIL" and lv["ANTHROPIC_API_KEY"] == "FAIL"
    assert lv["ALTRULIST_DEV_ACCOUNTS"] == "FAIL" and lv["ANTHROPIC budgets"] == "FAIL"
