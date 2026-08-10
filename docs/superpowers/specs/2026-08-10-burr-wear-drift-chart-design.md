# Burr-Wear Drift Chart — Design

Date: 2026-08-10
Status: Approved
Backlog: `BACKLOG.md` item 1. Fills the V1 stub withdrawn in the UI-redesign spec
(`2026-07-20-groundscope-ui-redesign-design.md` §3 / "Out of Scope (V1)").

## Purpose

Make burr wear visible on the Library's burr-set detail pane: a chart of D50 at comparable
grind settings across that burr set's sessions. Rising D50 at the same setting over time is
the wear signal. Replaces the `_DRIFT_NOTICE` placeholder QLabel in
`groundscope/qt/library/burr_set_pane.py`.

## Semantics

- **Grouping ("comparable setting"):** runs are grouped by `grind_setting` normalized with
  `str.strip()` then `str.casefold()`. Exact match after normalization; `"2.5"` and `"2.4"`
  are different groups. No numeric parsing, no bucketing.
- **Run inclusion:** a run is dropped from the chart when any of: `excluded` is truthy,
  `d50_um` is missing or non-finite, `grind_setting` is missing or blank after strip.
  Legacy runs (NULL `session_id`) never enter — the pane only receives runs keyed by session.
- **Point:** one point per (session, setting group) = `statistics.median` of surviving runs'
  `d50_um` in that session at that setting.
- **X-axis:** session order, not calendar time. The burr set's sessions sorted oldest → newest
  by `started_at` (ties broken by `id`), 1-indexed. Positions are global to the burr set so
  every line shares the same x scale; a session with no point for a given setting is skipped
  by that line (the line connects across the gap). Axis label: "Session (order)"; integer ticks.
- **Y-axis:** "D50 (µm)".
- **Series filter:** a setting group gets a line only if it has points in ≥ 2 distinct
  sessions (one point cannot show drift). Legend labels each line with the group's raw
  (un-normalized) setting string as first encountered while iterating sessions in x-axis
  order, runs in the order the caller supplies them.
- **No target band:** targets are per-session (`Session.target_d50_um`); a burr-set-level
  chart has no single target to draw.

## Widget

New file `groundscope/qt/widgets/drift_chart.py`, class `DriftChart(QFrame)`:

- Follows the `TrendChart` pattern: objectName `"Card"`, matplotlib `FigureCanvasQTAgg`,
  `Figure(figsize=(5.0, 3.2), dpi=120, facecolor=theme.BG_CARD)`, empty-state text via
  centered axes-off message.
- Duck-typed inputs; never imports `SavedRun`, `LoadedRun`, or `data.models.*`. Sessions need
  `id`, `started_at`; runs need `grind_setting`, `d50_um`, `excluded`.
- API: `set_sessions(sessions, runs_by_session)` where `runs_by_session` maps session id →
  list of run objects.
- Series colors: matplotlib default color cycle (multiple distinct hues; `theme.ACCENT` alone
  cannot distinguish series).
- Aggregation lives in pure module-level helpers (no Qt imports needed to test them),
  returning per-group series of `(x, median_d50)` pairs plus the display label.
- Empty states:
  - No sessions: "No sessions yet."
  - Sessions but no group passes the ≥ 2-session filter: "No setting used in 2+ sessions
    yet — drift needs repeat settings."

## Data flow & pane changes

- `groundscope/qt/library_view.py::_render_burr_set` already queries
  `repository.session_runs(db, session.id, include_excluded=True)` per session to build run
  counts. Keep the query; pass the full run lists through as
  `runs_by_session: dict[int, list]` instead of bare counts.
- `BurrSetDetailPane.set_burr_set(burr_set, sessions, runs_by_session)` replaces the
  `run_counts` parameter; the Runs column derives its count via `len()` (still counting
  excluded runs, as today). The chart filters excluded runs itself, mirroring `TrendChart`.
- The pane removes the `_DRIFT_NOTICE` QLabel and adds a `DriftChart` below the sessions
  table. The module docstring's withdrawal note is replaced with a description of the chart.
- `burr_set=None` clears the chart along with the rest of the pane.
- The `set_burr_set` signature change touches existing pane tests; edits are logged in
  `.claude/test-change-log.md` as a requirement change.

## Edge cases

- Session with zero surviving runs: holds its x slot, contributes no points.
- All runs missing settings, or every group single-session: sessions table renders normally,
  chart shows the not-enough-data empty state.
- NaN/inf `d50_um` filtered by the same finiteness check `TrendChart` uses.

## Testing

- Unit tests for the aggregation helpers: normalization (whitespace, case), median math,
  ≥ 2-session filter, drops (excluded / NaN d50 / blank setting), session-order tie-break,
  gap handling.
- Offscreen widget tests: both empty states; a populated chart smoke test (series count,
  axis labels, legend entries).
- Library integration: `_render_burr_set` path renders the chart without error; pane tests
  updated for the new signature (logged).
- Core analysis modules (`groundscope/analysis`, `groundscope/core`) untouched; baseline
  360 tests stay green.

## Out of scope

- Cross-session compare overlay (backlog item 2).
- Numeric bucketing of settings (revisit only if real data shows string matching too strict).
- Per-line trend fitting / slope annotation.
