# Truly web app and widget (Phase 3C, local)

Run: `.\.venv\Scripts\python -m altrulist.web` then open http://127.0.0.1:8765/ (demo page with the
floating launcher) or http://127.0.0.1:8765/chat (full-screen). The terminal also prints the admin
URL (`/admin?token=...`, this computer only). Stdlib only (no FastAPI needed); loopback bind;
cached directory; MOCK AI; no paid calls. `--live` allows a read-only fetch if the cache is
missing; `--branding file.json`, `--allow-origin https://host` (CORS for embedding), `--no-log`.

## Embedding (later, staging first)
`<script src="https://TRULY-HOST/widget.js" data-mode="launcher"></script>`
Options: `data-mode=page`, `data-open=true`, `data-api=URL`, `data-first-message=text`.
The widget renders in a shadow DOM so site CSS can't break it. Branding JSON keys: name, tagline,
primary_color, accent_color, text_color, background_color (#rrggbb), font_family,
launcher_label, logo_text, position (left/right), welcome, suggestions. Invalid values are ignored.

## API
`GET /api/config`, `POST /api/session | chat | feedback | reset | end` (JSON), `GET /healthz`;
admin: `GET /api/admin/summary`, `POST /api/admin/pause | refresh`.

## Security
- Session id (256-bit) is sent in the JSON body, not a cookie: no CSRF surface. POST needs
  `Content-Type: application/json` and an allowed Origin (same-origin or `--allow-origin`).
- Per-IP limits (90 requests/min, 10 new sessions/min) plus the engine's per-session limits;
  8 KB body cap; 15 s socket timeout; sessions idle out after 30 min.
- Strict CSP (no inline script/style, `script-src 'self'`), nosniff, no-store, frame deny. The
  widget uses `textContent` only; links are re-validated (http/https, no credentials).
  Vendor text is already sanitised server-side (`safe_vendor_text`) and replies are audited.
- Prompt injection: the model never sees vendor text or writes vendor facts (DECISIONS #17).
- Admin: loopback only, random per-run token, HttpOnly SameSite=Strict cookie, never CORS.
- Privacy: no message text stored; "Forget" clears remembered needs, "Delete conversation"
  removes the session; the page also asks the server to delete it on close.
- Not covered yet (needed before public hosting): TLS, a reverse proxy/WAF, trusted
  X-Forwarded-For handling, persistent shared session store if more than one process.
