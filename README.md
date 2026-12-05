# Cover Relay

A small open-source REST API for **short-lived hosting of music track cover art**, designed for Discord Rich Presence (RPC) clients. A client uploads the cover of the currently playing track and receives a public HTTPS URL it can put into Discord RPC assets. The image disappears automatically when its TTL expires — no accounts, no database, no cost.

Everything is stored **in RAM only** (no SQLite, no Redis, no files), so the service is stateless by design and safe to restart at any time. All data is wiped on every restart, which fits Render's free tier perfectly.

## Features

- `POST /api/covers` — upload a JPEG/PNG/WebP cover, get a public URL
- `GET /api/covers/{cover_id}` — fetch the image (public, used directly by Discord)
- `DELETE /api/covers/{cover_id}` — delete a cover early (owner session only)
- `POST /api/sessions` — create a session, receive a cryptographically random API token
- `POST /api/sessions/heartbeat` — keep the session alive
- `DELETE /api/sessions` — terminate the session and delete all its covers
- `GET /health` — health check for Render and monitoring
- A Material 3 Expressive landing page at `/` and a documentation page with a **live API playground** at `/docs` (optional — see [The website](#the-website))
- Swagger UI at `/api/docs`, ReDoc at `/redoc`
- Background cleanup task (every 30 s): expired covers, covers of inactive sessions, and terminated session data

## Limits (enforced server-side)

| Parameter | Limit |
|---|---:|
| Max TTL | 3600 s |
| Default TTL | 300 s |
| Min TTL | 1 s |
| Max image size | 5 MB |
| Max resolution | 2048×2048 |
| Max live covers per session | 2 |
| Max uploads | 10 / minute per session |
| Heartbeat timeout | 120 s |

Additional protections:

- The real image format is detected with **Pillow** — the client's MIME type is never trusted.
- Corrupted and truncated images are rejected (`415`).
- Decompression bombs are blocked via `PIL.Image.MAX_IMAGE_PIXELS` before decoding (`413`).
- Oversized files are rejected while streaming the upload, without buffering (`413`).
- Covers cannot be renewed or extended — the expiry is fixed at upload time. Upload a new cover instead.
- API tokens are generated with `secrets.token_urlsafe` and only stored as SHA-256 hashes.
- Tokens are never logged; requests are identified by the bearer token, **not by IP address**.
- Rate limiting, size checks, and TTL clamping are applied regardless of what the client sends.

## Local run

Requires Python 3.12+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

PORT=8000 python main.py
```

Then open <http://localhost:8000/docs> to explore the API, or run the tests:

```bash
pip install -r requirements-dev.txt
python -m pytest tests -q
```

## Deploy to Render (free)

The service runs as a standard Render **Web Service** (no Docker, no Blueprint needed):

1. Push this repository to GitHub.
2. In the Render dashboard: **New → Web Service**, connect the repository.
3. Use these settings (the free plan works as-is):
   - runtime: **Python 3**
   - build command: `pip install -r requirements.txt`
   - start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"`
4. Optionally set `PUBLIC_BASE_URL` to the public URL Render generated for **your** deployment (something like `https://<your-service>.onrender.com`), so returned cover URLs always use the canonical domain instead of the forwarded request host.

A live instance is running at **https://cover-hosting.onrender.com**.

No Docker, no paid features. The service reads the `PORT` environment variable provided by Render automatically.

### Keep it awake (optional)

Free Render services sleep after 15 minutes without incoming traffic, and the first request after a cold start takes tens of seconds. A free uptime monitor such as [UptimeRobot](https://uptimerobot.com) pings the service regularly and keeps it awake:

1. Sign up at [uptimerobot.com](https://uptimerobot.com) (the free plan is enough).
2. Click **New** (Add New Monitor) and put your service's health URL into **URL to monitor**: `https://<your-service>.onrender.com/health`.
3. Leave everything else untouched — the defaults already fit: **Monitor type: HTTP / website monitoring**, **Monitor interval: 5 minutes**.

That's it. The monitor sends a HEAD request every 5 minutes, and the `/health` endpoint answers both GET and HEAD, so no paid plan is needed on UptimeRobot's side either.

**One caveat: Render's free plan gives 750 instance-hours per month per account.** A single always-on service uses about 744 of them (24 h × 31 days), so one service just barely fits — but if you keep more than one free web service awake on the same account (or run any other free service there), the monthly hours can run out and your free services will stop until the next month. If that happens, either reduce the number of services or let some of them sleep.

## API examples

Create a session:

```bash
curl -X POST https://cover-hosting.onrender.com/api/sessions
# {"session_id":"...","token":"...","created_at":"...","heartbeat_timeout_seconds":120}
```

Upload a cover (TTL is optional, clamped to 1–3600 s, default 300):

```bash
curl -X POST https://cover-hosting.onrender.com/api/covers \
  -H "Authorization: Bearer <token>" \
  -F "file=@cover.png" \
  -F "ttl=60"
# {"cover_id":"...","url":"https://cover-hosting.onrender.com/api/covers/<id>",
#  "ttl_seconds":60,"expires_at":"...","media_type":"image/png",
#  "width":1000,"height":1000,"size_bytes":12345}
```

Fetch (no auth — this is the URL you pass to Discord RPC):

```bash
curl -O https://cover-hosting.onrender.com/api/covers/<cover_id>
```

Keep the session alive (send at least every 120 s):

```bash
curl -X POST https://cover-hosting.onrender.com/api/sessions/heartbeat \
  -H "Authorization: Bearer <token>"
```

Delete a cover / terminate the session:

```bash
curl -X DELETE https://cover-hosting.onrender.com/api/covers/<cover_id> -H "Authorization: Bearer <token>"
curl -X DELETE https://cover-hosting.onrender.com/api/sessions -H "Authorization: Bearer <token>"
```

## Discord RPC integration (Python)

```python
import mimetypes
import os
import time

import requests
from pypresence import Presence

API = "https://cover-hosting.onrender.com"  # your Render URL


def get_cover_url(track_art_path: str, ttl: int = 120) -> str | None:
    """Upload the current track's art and return a public URL."""
    mime = mimetypes.guess_type(track_art_path)[0] or "image/png"
    with open(track_art_path, "rb") as f:
        resp = requests.post(
            f"{API}/api/covers",
            headers={"Authorization": f"Bearer {os.environ['COVER_RELAY_TOKEN']}"},
            files={"file": (os.path.basename(track_art_path), f, mime)},
            data={"ttl": ttl},
            timeout=10,
        )
    if resp.status_code != 201:
        return None
    return resp.json()["url"]


def main() -> None:
    rpc = Presence(os.environ["DISCORD_APP_ID"])
    rpc.connect()

    last_beat = 0.0
    current_track, cover_url = None, None

    while True:
        track = poll_current_track()  # your music player integration

        if track != current_track:
            current_track = track
            art_path = extract_album_art(track)  # your cover extraction
            cover_url = get_cover_url(art_path) if art_path else None

        now = time.time()
        if now - last_beat > 60:
            requests.post(
                f"{API}/api/sessions/heartbeat",
                headers={"Authorization": f"Bearer {os.environ['COVER_RELAY_TOKEN']}"},
                timeout=10,
            )
            last_beat = now

        rpc.update(
            details=track.title,
            state=track.artist,
            large_image=cover_url,  # Discord fetches the URL server-side
            large_text=track.album,
        )
        time.sleep(15)


if __name__ == "__main__":
    main()
```

Create the token once at startup (`POST /api/sessions`) and keep it in `COVER_RELAY_TOKEN`. Heartbeat regularly, and call `DELETE /api/sessions` when your client exits.

## The website

The service serves two static pages, styled entirely with [M3 Expressive Web](https://m3e.kyralabs.dev) (`@kyralabs/m3exp-web`) — Material 3 Expressive design tokens, CSS classes, web components, Google Sans Flex and a Material Symbols subset:

- `/` — landing page describing the project, with a link to this GitHub repository
- `/docs` — documentation: quick start, endpoint reference, limits, a live playground that calls the real API from the browser, a Discord RPC example and Render deployment instructions

The site is **entirely optional**. It lives in the `static/` directory and is wired in by `app/site.py`: if `static/index.html` is present, `/` and `/docs` serve the pages; delete the `static/` directory (or just its HTML pages) and the API keeps working — `/` returns a short service description and `/docs` returns the API reference as plain JSON. Nothing else changes, so a bare rehost without the front-end is a one-line deletion.

The prebuilt assets are vendored in `static/vendor/m3e/` (CSS bundle, web-components bundle, fonts, library license). To rebuild them after a library update:

```bash
npm install @kyralabs/m3exp-web @kyralabs/m3e-elements @kyralabs/m3e-tokens @kyralabs/m3e-icons esbuild
npx esbuild site.css --bundle --minify --loader:.woff2=file --asset-names=fonts/[name]-[hash] --outdir=build --entry-names=m3e
npx esbuild elements.js --bundle --minify --format=esm --outfile=build/m3e-elements.js
npx m3e-icons subset --names home,cloud_upload,… --out build/icons.woff2 --css build/icons.css
npx m3e-theme --seed "#B3266E" --variant expressive > build/theme.css
```

## Error handling

The API returns predictable JSON errors:

| Status | Meaning |
|---|---|
| `401` | Missing/invalid bearer token |
| `404` | Cover not found, expired, or owned by another session |
| `409` | Session already holds 2 live covers |
| `413` | Image larger than 5 MB, resolution above 2048×2048, or decompression bomb |
| `415` | Corrupted or unsupported image format (only JPEG/PNG/WebP) |
| `422` | Malformed request body or form field |
| `429` | More than 10 uploads per minute |

```python
resp = requests.post(url, headers=auth, files=files, data={"ttl": 60})
if resp.status_code == 201:
    cover_url = resp.json()["url"]
elif resp.status_code == 409:
    # delete the old cover first, then retry
    requests.delete(f"{API}/api/covers/{old_id}", headers=auth)
elif resp.status_code == 429:
    time.sleep(10)  # rate limited, retry shortly
else:
    print("Upload failed:", resp.json()["detail"])
```

## Render free tier caveats

- **In-memory storage is per instance.** RAM is not shared between multiple instances, so this service is meant to run as a single free instance. With more than one instance, a cover uploaded to instance A will not be visible on instance B.
- **Restarts wipe everything.** Free Render services sleep after 15 minutes of inactivity and can restart at any time. All covers and sessions are lost on restart — clients must be prepared to re-create a session and re-upload. This is by design: covers are ephemeral.
- **Cold starts.** After the service sleeps, the first request takes tens of seconds to boot. If Discord shows a broken image during a cold start, the RPC client should simply re-upload.
- **Heartbeat matters.** A session that hasn't heartbeated for 120 s is cleaned up along with its covers. Send a heartbeat at least once a minute from long-running clients.

## Project layout

```
app/
  config.py    # limits from environment variables
  images.py    # Pillow validation, decompression-bomb protection, re-encoding
  main.py      # FastAPI routes, auth, background cleanup
  site.py      # optional front-end wiring (pages, or JSON docs when static/ is gone)
  storage.py   # thread-safe in-memory session/cover store
static/        # optional website (landing, docs page, vendored M3E assets) — deletable
main.py        # uvicorn entry point ($PORT aware)
tests/         # API, limit, auth and cleanup tests
```

## License

MIT — use it, fork it, self-host it.
