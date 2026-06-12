# QuantTrendCurve — Frontend + Tauri desktop app

A single-page UI: a searchable, index-filterable stock list on the left; an
interactive price chart on the right (candlestick/line, volume, SMA 50/200,
range buttons). It talks to the FastAPI backend over HTTP, so the *same* files
run both in a browser and inside the Tauri Mac app.

```
frontend/
├── index.html      # layout
├── styles.css      # dark theme
├── config.js       # API base URL (default http://127.0.0.1:8000/api)
└── app.js          # all logic: list, search, chart, indicators
src-tauri/          # Tauri v2 desktop shell (Rust)
package.json        # Tauri CLI scripts
app-icon.png        # icon source -> `npm run icon` generates the set
run-dev.sh          # starts backend + Tauri together
```

## Quick way to see it (browser, no Tauri needed)

1. Start the backend (after the historical backfill from the main README):

   ```bash
   cd backend && source .venv/bin/activate
   uvicorn main:app --port 8000
   ```

2. Serve the frontend in another terminal and open it:

   ```bash
   cd frontend
   python3 -m http.server 5173
   # open http://localhost:5173
   ```

   (Opening `index.html` directly via `file://` also works, but a tiny static
   server avoids browser quirks.)

Click a stock, search by name/symbol, switch index tabs, toggle candles/line,
SMA 50/200, volume, and the range buttons.

## Run as the Tauri Mac app

### One-time prerequisites
- **Rust** (toolchain): https://rustup.rs → `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh`
- **Xcode Command Line Tools**: `xcode-select --install`
- **Node.js 18+** (for the Tauri CLI): https://nodejs.org

### Build & run
```bash
cd QuantTrendCurve

npm install              # installs the Tauri CLI
npm run icon             # generates src-tauri/icons/* from app-icon.png

# easiest: start backend + app together
./run-dev.sh

# …or manually, in two terminals:
#   (1) cd backend && uvicorn main:app --port 8000
#   (2) npm run dev
```

`npm run dev` opens the QuantTrendCurve window. To produce a distributable
`.app` / `.dmg`:

```bash
npm run build
# output under src-tauri/target/release/bundle/
```

## How the pieces connect

```
Tauri window (frontend/*)  ──HTTP──▶  FastAPI (backend/main.py)  ──▶  SQLite
        │                                        │
   Lightweight Charts                       Yahoo Finance (curl_cffi)
```

The webview just does normal `fetch()` calls to `127.0.0.1:8000`. CSP is disabled
in `tauri.conf.json` so those localhost calls are allowed during development.

## Notes / next steps
- **Backend bundling:** for a true double-click app that needs no separate
  `uvicorn` step, package the backend with PyInstaller and register it as a Tauri
  *sidecar* (`externalBin`) so the app launches it automatically. That's a
  deliberate next milestone — dev mode (two processes) is simplest for now.
- **Config:** to point the app at a deployed API later (the web version), change
  `API_BASE` in `frontend/config.js`.
- **Chart library:** TradingView Lightweight Charts v4.2.0, loaded from unpkg CDN.
  For a fully offline desktop app, vendor it locally instead of the CDN link.
