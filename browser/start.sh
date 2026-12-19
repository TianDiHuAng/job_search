#!/bin/sh
set -eu

Xvfb "$DISPLAY" -screen 0 1440x1000x24 -nolisten tcp &
xvfb_pid=$!

# Optional VNC bridge so a human can complete a site login manually (e.g. Boss)
# against the headed Chromium on the Xvfb display. The compose file publishes
# this only on the host loopback. Set BROWSER_VNC_PASSWORD to require a password.
if command -v x11vnc >/dev/null 2>&1; then
  if [ -n "${BROWSER_VNC_PASSWORD:-}" ]; then
    x11vnc -display "$DISPLAY" -forever -shared -rfbport 5900 \
      -listen 0.0.0.0 -passwd "$BROWSER_VNC_PASSWORD" >/tmp/x11vnc.log 2>&1 &
  else
    x11vnc -display "$DISPLAY" -forever -shared -rfbport 5900 \
      -listen 0.0.0.0 -nopw >/tmp/x11vnc.log 2>&1 &
  fi
  vnc_pid=$!
  trap 'kill "$vnc_pid" "$xvfb_pid" 2>/dev/null || true' EXIT INT TERM
else
  trap 'kill "$xvfb_pid" 2>/dev/null || true' EXIT INT TERM
fi

python -m app.crawler.browser_api
