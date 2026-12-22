#!/bin/sh
set -eu

# Crawl targets (Boss/Liepin/Shixiseng) are domestic sites and must be reached
# directly. Ignore any proxy inherited from the host environment.
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy 2>/dev/null || true

Xvfb "$DISPLAY" -screen 0 1440x1000x24 -nolisten tcp &
xvfb_pid=$!
trap 'kill "$xvfb_pid" 2>/dev/null || true' EXIT INT TERM

# Manual (human-in-the-loop) login VNC is strictly opt-in and FAIL-CLOSED:
# x11vnc is started ONLY when BROWSER_VNC_PASSWORD is non-empty, so an
# unauthenticated VNC bridge can never expose the headed Chromium that holds a
# logged-in Boss session. Set BROWSER_VNC_PASSWORD to enable manual login.
if [ -n "${BROWSER_VNC_PASSWORD:-}" ]; then
  if command -v x11vnc >/dev/null 2>&1; then
    x11vnc -display "$DISPLAY" -forever -shared -rfbport 5900 -listen 0.0.0.0 -passwd "$BROWSER_VNC_PASSWORD" >/tmp/x11vnc.log 2>&1 &
    vnc_pid=$!
    trap 'kill "$vnc_pid" "$xvfb_pid" 2>/dev/null || true' EXIT INT TERM
  else
    echo "jobpilot-browser: BROWSER_VNC_PASSWORD is set but x11vnc is not installed; manual-login VNC is DISABLED." >&2
  fi
else
  echo "jobpilot-browser: BROWSER_VNC_PASSWORD is not set; manual-login VNC is DISABLED (fail-closed). Set BROWSER_VNC_PASSWORD to enable it." >&2
fi

python -m app.crawler.browser_api
