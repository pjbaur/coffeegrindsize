# Groundscope Backlog

Handoff document for resuming work in a fresh session. Written 2026-08-10, immediately after
the Session Cockpit redesign shipped.

## Where things stand

- **Session Cockpit redesign is complete and shipped**: implemented, polished, whole-branch
  reviewed, version bumped to **3.0.0**, tagged `v3.0.0`, merged to master as **PR #2**, CI
  green. Branch `main` is in sync with `origin/master`.
- Test suite: **418 passing** via `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q`.
  Lint: `uv run --extra dev ruff check .` clean.
- Core analysis modules (`groundscope/analysis`, `groundscope/core`) are regression-locked —
  untouched throughout the redesign; keep it that way unless requirements change.

## How to resume (any item below)

1. Read the last 2–3 entries in `.claude/work-log.md` (per CLAUDE.md session protocol).
2. Design spec: `docs/superpowers/specs/2026-07-20-groundscope-ui-redesign-design.md`.
   Implementation plan (executed): `docs/superpowers/plans/2026-07-22-session-cockpit.md`.
3. Verify baseline before changing anything:
   `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q` → expect 418 passed.

## Outstanding items

### 1. Burr-wear drift chart — SHIPPED 2026-08-10

Done: spec `docs/superpowers/specs/2026-08-10-burr-wear-drift-chart-design.md`, plan
`docs/superpowers/plans/2026-08-10-burr-wear-drift-chart.md`. `DriftChart` widget +
`drift_series` aggregation in `groundscope/qt/widgets/drift_chart.py`; stub label replaced
in `burr_set_pane.py`. Original item text kept below for context.

Long-term chart on the burr-set detail pane: D50 at comparable grind settings across sessions,
making burr wear visible over time.

- Deliberately stubbed in V1 per spec §3 / "Out of Scope (V1)".
- Stub location: `groundscope/qt/library/burr_set_pane.py` — the `_DRIFT_NOTICE` QLabel
  ("Long-term drift chart … not available yet") is the placeholder to replace. The module
  docstring (top of file) documents the withdrawal decision.
- No schema change needed: sessions and their runs already carry `grind_setting`, `d50_um`,
  and timestamps. Chart likely reuses the matplotlib embedding pattern from
  `groundscope/qt/widgets/trend_chart.py` / `session_psd_chart.py`.
- Open design question to settle first: what counts as a "comparable setting" across sessions
  (exact string match on `grind_setting` vs. numeric bucketing).

### 2. Cross-session compare overlay — SHIPPED 2026-08-11

Done: spec `docs/superpowers/specs/2026-08-10-cross-session-compare-overlay-design.md`, plan
`docs/superpowers/plans/2026-08-10-cross-session-compare-overlay.md`. Compare charts + pane in
`groundscope/qt/widgets/compare_charts.py` / `groundscope/qt/library/compare_pane.py`; sidebar
multi-select (2-4 sessions) in `sidebar.py`. Original item text kept below for context.

Cmd+click two sessions in the Library tree → overlay their trend charts and PSD curves.

- Spec §3 leaves room for it; no V1 commitment, nothing built.
- Ingredients exist: per-run `psd_json` snapshots (ghosted-curve drawing already implemented
  in the cockpit's PSD chart) and the trend chart widget.
- Main work: multi-select in `groundscope/qt/widgets/sidebar.py` tree + a compare detail pane
  in `groundscope/qt/library/`.

### 3. macOS packaging — SHIPPED 2026-08-11 (headless verification only)

Done: spec `docs/superpowers/specs/2026-08-11-macos-packaging-design.md`, plan
`docs/superpowers/plans/2026-08-11-macos-packaging.md`. Build instructions in
`packaging/README.md`. Headless verification is complete (`packaging/smoke_bundle.sh`
passes); **the manual GUI pass — cocoa rendering and styling — is still outstanding**.
The bundle is ad-hoc signed only — Developer ID signing and notarization remain a
follow-up. Further follow-ups in item 5. Original item text kept below for context.

Listed as a Known Issue in `CLAUDE.md`. Produce an app bundle from the current Groundscope
packaging (`pyproject.toml`, entry point `groundscope.qt.app:main`). Do **not** treat the old
`App/` artifacts as a source of truth. Nothing started.

### 4. Continuity Camera / clipboard capture

Additional capture paths beyond drag-drop and watch folder. Spec explicitly deferred
("drag-drop and watch folder only" in V1). Entry points would sit alongside the existing
drop/watch handling in `groundscope/qt/session_view.py` and
`groundscope/qt/session_controller.py`.

### 5. macOS packaging follow-ups

Recorded 2026-08-11 from the whole-branch review of the packaging work
(`.superpowers/sdd/2026-08-11-macos-packaging/final-review.md`). None blocked the merge;
all three are gaps between "builds on the machine it was built on" and "an app we hand to
users."

**5a. Cold start costs ~24s on every launch.** Measured: `matplotlib.font_manager` alone is
**18.8s cold vs 0.2s warm** on the validated Intel host. Cause: PyInstaller's
`pyi_rth_mplconfig` runtime hook sets `MPLCONFIGDIR` to a fresh temp dir *unconditionally*
(it does not honour a pre-existing value) and deletes it at exit, so matplotlib rebuilds its
font cache every single launch. Users have no workaround — exporting `MPLCONFIGDIR` is
overwritten. Fix direction: a project runtime hook ordered *after* PyInstaller's that
repoints `MPLCONFIGDIR` at a persistent cache directory; `groundscope/data/storage.py`
already resolves a persistent dir via `platformdirs`, so the pattern exists. A splash screen
treats the symptom, not the cause. The 18.8s figure is recorded here so nobody has to
re-derive it.

**5b. Architecture policy is undecided.** `packaging/groundscope.spec` uses
`target_arch=None`, so the bundle matches the build host; the validated artifact is thin
`x86_64` from a native Intel Mac. Decide between build-per-host, a `universal2` bundle, and
Intel-only-plus-Rosetta (Apple has signalled Rosetta is winding down). Until then the gotcha
in `packaging/README.md` documents the situation. Apple Silicon behaviour has never been
tested — no arm64 machine was available.

**5c. macOS CI job.** Out of scope for the packaging branch, correctly so. **When this is
picked up, fix these two `packaging/smoke_bundle.sh` bugs first** — both turn a CI *failure*
into a CI *hang*, which is materially worse:
- `:49` — `wait "$PID"` can block forever after SIGTERM.
- `:78` — a non-numeric `STARTUP_TIMEOUT` makes the timeout branch never fire. The `[` sits
  in an `if` condition, which `set -e` exempts, so the script waits indefinitely while
  emitting one "integer expected" line per second rather than aborting.

**5d. Signing and notarization.** Tracked as prose in item 3 above: the bundle is ad-hoc
signed (PyInstaller's default), not Developer ID signed and not notarized, so Gatekeeper
requires right-click → Open on another Mac. Whoever picks this up replaces an existing
signature rather than starting from an unsigned bundle.

### 6. First-run empty state: guided chain to the first session — SHIPPED 2026-08-12

Done: spec `docs/superpowers/specs/2026-08-12-first-run-guided-chain-design.md`, plan `docs/superpowers/plans/2026-08-12-first-run-guided-chain.md`. Original problem text kept below for context.

Found 2026-08-12 during the manual GUI pass of the packaged app: on a fresh database,
File → New Session shows two empty combos and a disabled OK. Grinder creation lives only
in the sidebar right-click menu (`sidebar.py:281`); nothing points a first-run user at it.

When no burr set exists anywhere, `MainWindow._new_session` chains the existing dialogs —
New Grinder → New Burr Set (grinder preselected) → New Session (burr set preselected).
Cancel anywhere aborts; created entities stay. Any existing burr set → behavior unchanged.

## Minor / hygiene (non-blocking)

- **Historical prose mentions**: a handful of comments/docstrings narrate retired widgets
  (`QtAnalysisController`, `HistogramPanel`, `StepPanel`) in past tense. Audited in Phase 8a/8b
  and confirmed accurate as written; could be trimmed for tidiness. List is in the
  `[2026-07-22]` Phase 8a work-log entry.
- **Intermittent test teardown message**: `FigureCanvasQTAgg already deleted` occasionally
  appears during pytest teardown. Zero occurrences across the last 3 full runs; harmless so
  far. If it recurs, chase figure lifecycle in the chart widgets' `closeEvent`/deleteLater
  paths.

## Housekeeping already done (this commit)

- Deleted stale `CLAUDE_GROUNDSCOPE.md` (outdated pre-cockpit copy of `CLAUDE.md`).
- Gitignored local sample shots (`CoffeeGrindSize*.png`); the file stays on disk.

## Conventions reminder

- Maintain `.claude/work-log.md` (append-only) per project CLAUDE.md.
- Never modify tests without logging in `.claude/test-change-log.md`.
- Commits end with: `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.
