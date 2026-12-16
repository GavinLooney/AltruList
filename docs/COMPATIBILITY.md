# Python compatibility

Checked 2026-12-16 on the local interpreter (Python 3.15.2, Windows):

| Dependency | Latest on PyPI | Resolves on 3.15 | Notes |
|---|---|---|---|
| anthropic | 2.22.0 | yes (pure-Python wheel) | extra `ai` |
| stripe | 17.1.0 | yes (pure-Python wheel) | extra `stripe` |
| pytest / pytest-cov / ruff | 9.2.0 / 7.1.0 / 0.17.7 | yes (installed, tests run) | extra `dev` |

## Caveats
- For anthropic and stripe I verified that pip can resolve and download them. I did not install
  them or import them at runtime, because that wasn't needed in Phase 1. Re-verify when Truly and
  billing are built.
- The project declares `requires-python >=3.11`. Only 3.15 has been exercised locally.
- Hosting is unknown. Many managed hosts lag the newest Python. **Recommendation:** target 3.12 or
  3.13 in production, and add that version to local/CI testing before Phase 4. Choose a host that
  offers it. Confirm in Phase 2.
- Python services are separate from WordPress (PHP). Python version does not affect the WP site.
- Note: `anthropic` major versions have moved (now 2.x); pin exact versions in a lock file before
  first deploy and review SDK changelogs on upgrade.
