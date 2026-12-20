# NEXUS web deployment (quick start)

## Option A - Render, Railway, Fly.io or Google Cloud Run (Docker)
1. Create a new Web Service from this folder (or a Git repo containing it).
2. Runtime: Docker (the included Dockerfile). Port is read from $PORT automatically.
3. No environment variables are required. GODSEYE_NO_DB=1 is already set (no MySQL).
4. Deploy. You get an https:// URL worldwide. Add your own domain in the host's settings.

## Option B - any Python host without Docker
Build: pip install -r requirements-web.txt
Start: gunicorn --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 120 server:app
Env:   GODSEYE_NO_DB=1

## Before making it public
- Add access control or rate limiting at the host/Cloudflare layer. The app has no login, and /api/ai calls a paid third-party service.
- Review the provider terms listed in README.md and PUBLISHING.md, including undisclosed sources (CoinGecko, Yahoo Finance, a GitHub-hosted camera list).
- Keep MySQL off on a public host. Tracking endpoints are localhost-only, but /api/log is not; see the notes.
