# Groundscope Backlog

Handoff document for resuming work in a fresh session. Written 2026-08-10, immediately after
the Session Cockpit redesign shipped.

## Where things stand

- **Session Cockpit redesign is complete and shipped**: implemented, polished, whole-branch
  reviewed, version bumped to **3.0.0**, tagged `v3.0.0`, merged to master as **PR #2**, CI
  green. Branch `main` is in sync with `origin/master`.
- Test suite: **360 passing** via `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q`.
  Lint: `uv run --extra dev ruff check .` clean.
- Core analysis modules (`groundscope/analysis`, `groundscope/core`) are regression-locked —
  untouched throughout the redesign; keep it that way unless requirements change.

## How to resume (any item below)

1. Read the last 2–3 entries in `.claude/work-log.md` (per CLAUDE.md session protocol).
2. Design spec: `docs/superpowers/specs/2026-07-20-groundscope-ui-redesign-design.md`.
   Implementation plan (executed): `docs/superpowers/plans/2026-07-22-session-cockpit.md`.
3. Verify baseline before changing anything:
   `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q` → expect 374 passed.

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

### 3. macOS packaging — SHIPPED 2026-08-11

Done: spec `docs/superpowers/specs/2026-08-11-macos-packaging-design.md`, plan
`docs/superpowers/plans/2026-08-11-macos-packaging.md`. Build instructions in
`packaging/README.md`. The bundle is unsigned — signing and notarization remain a
follow-up. Original item text kept below for context.

Listed as a Known Issue in `CLAUDE.md`. Produce an app bundle from the current Groundscope
packaging (`pyproject.toml`, entry point `groundscope.qt.app:main`). Do **not** treat the old
`App/` artifacts as a source of truth. Nothing started.

### 4. Continuity Camera / clipboard capture

Additional capture paths beyond drag-drop and watch folder. Spec explicitly deferred
("drag-drop and watch folder only" in V1). Entry points would sit alongside the existing
drop/watch handling in `groundscope/qt/session_view.py` and
`groundscope/qt/session_controller.py`.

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
