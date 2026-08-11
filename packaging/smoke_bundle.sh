#!/usr/bin/env bash
#
# Smoke-check a built Groundscope.app.
#
#   bash packaging/smoke_bundle.sh dist/Groundscope.app
#
# Launches the bundled binary headless (QT_QPA_PLATFORM=offscreen), lets it get
# through full MainWindow construction, then asserts it is still alive with
# nothing alarming on stderr. That covers the entire class of PyInstaller
# defects: missing modules, missing resources, missing Qt plugins.
#
# What it does NOT cover: cocoa rendering and whether the UI looks right. Those
# need a human to open the .app. The cocoa plugin is checked for presence only.
set -euo pipefail

APP="${1:-dist/Groundscope.app}"
BIN="$APP/Contents/MacOS/Groundscope"
# Generous: the bundle rebuilds matplotlib's font cache on every launch
# (PyInstaller's mplconfig runtime hook points MPLCONFIGDIR at a fresh temp dir),
# which alone takes ~30s before any Groundscope code runs.
STARTUP_TIMEOUT="${STARTUP_TIMEOUT:-180}"

fail() { printf '\nFAIL: %s\n' "$1" >&2; exit 1; }
ok() { printf '  ok  %s\n' "$1"; }

printf 'Smoke-checking %s\n' "$APP"

[ -d "$APP" ] || fail "no bundle at $APP - build it first with: uv run --extra dev pyinstaller packaging/groundscope.spec --noconfirm"
[ -x "$BIN" ] || fail "no executable at $BIN"
ok "bundle and executable exist"

for plugin in libqcocoa.dylib libqoffscreen.dylib; do
    found="$(find "$APP/Contents" -name "$plugin" -print -quit)"
    [ -n "$found" ] || fail "Qt platform plugin $plugin is missing from the bundle"
done
ok "Qt platform plugins present (cocoa, offscreen)"

/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$APP/Contents/Info.plist" >/dev/null 2>&1 \
    || fail "Info.plist has no CFBundleIdentifier"
[ -f "$APP/Contents/Resources/Groundscope.icns" ] || fail "icon missing from Contents/Resources"
ok "Info.plist and icon in place"

WORKDIR="$(mktemp -d)"
LOG="$WORKDIR/startup.log"
PID=""
cleanup() {
    if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
        kill "$PID" 2>/dev/null || true
        wait "$PID" 2>/dev/null || true
    fi
    rm -rf "$WORKDIR"
}
trap cleanup EXIT

# Point the app at a throwaway data dir so smoke runs never touch the real library.
QT_QPA_PLATFORM=offscreen \
GROUNDSCOPE_DATA_DIR="$WORKDIR/data" \
    "$BIN" >"$LOG" 2>&1 &
PID=$!

# Wait for a POSITIVE signal that startup finished rather than a fixed sleep.
# The app creates its SQLite file while building MainWindow, so the file
# appearing means Groundscope got all the way through construction. A bare
# `sleep N; kill -0` passes while the process is still stuck in imports, which
# makes every check below vacuous - the app has not run any of its own code yet.
DB="$WORKDIR/data/groundscope.db"
printf '  ..  waiting up to %ss for startup to complete\n' "$STARTUP_TIMEOUT"
waited=0
while [ ! -f "$DB" ]; do
    if ! kill -0 "$PID" 2>/dev/null; then
        printf '\n--- captured output ---\n' >&2
        cat "$LOG" >&2
        fail "the app exited during startup"
    fi
    if [ "$waited" -ge "$STARTUP_TIMEOUT" ]; then
        printf '\n--- captured output ---\n' >&2
        cat "$LOG" >&2
        fail "startup did not complete within ${STARTUP_TIMEOUT}s (no $DB); the app is alive but never finished building its main window"
    fi
    sleep 1
    waited=$((waited + 1))
done
ok "startup completed in ~${waited}s (main window built)"

if ! kill -0 "$PID" 2>/dev/null; then
    printf '\n--- captured output ---\n' >&2
    cat "$LOG" >&2
    fail "the app exited during startup"
fi
ok "process survived startup"

while IFS='|' read -r pattern description; do
    if grep -qF "$pattern" "$LOG"; then
        printf '\n--- captured output ---\n' >&2
        cat "$LOG" >&2
        fail "$description"
    fi
done <<'PATTERNS'
Traceback (most recent call last)|the app raised an exception during startup
ModuleNotFoundError|a module was excluded that the app actually needs
Groundscope QSS not found|the stylesheet did not make it into the bundle
could not find or load the Qt platform plugin|Qt platform plugin failed to load
PATTERNS
ok "startup output is clean"

printf '\nPASS  %s (%s)\n' "$APP" "$(du -sh "$APP" | cut -f1)"
printf 'Note: headless check. Cocoa rendering and visual correctness still need a manual pass.\n'
