# Groundscope UI Redesign: Session Cockpit

**Date:** 2026-07-20
**Status:** Approved design, pending implementation plan

## Problem

The current Qt UI stacks three paradigms without committing to any: a command
toolbar (Open Image / Threshold / Detect / Save Report), a five-step wizard
(stepper pills + step panel), and a library sidebar with metric-card dashboard.
Symptoms:

- Four separate ways to import an image (toolbar, sidebar button, sidebar drop
  card, step panel button).
- Stepper pills look clickable but are display-only.
- Step panel has a fixed 180px height that clips its content; it exposes the
  internal "Idle" mode as a user-facing button.
- Roughly 40% of the window is empty scaffolding ("No data" cards, empty
  histogram) before any analysis runs.
- Advanced analysis parameters live in the collections sidebar, unrelated to
  collections.
- Dead controls: toolbar "Settings" is unconnected; "Rename is not available
  yet"; "Save Report" opens a dialog titled "New Run".

## Design Decisions (from brainstorming)

1. **Primary usage model: dial-in session.** The user is at the grinder
   adjusting settings; the app optimizes the loop shoot → analyze → compare →
   adjust → repeat.
2. **Fixed rig, calibrate once.** Physical setup is stable within a session.
   Scale and analysis parameters are captured once per session and auto-applied
   to subsequent shots.
3. **Comparison surfaces:** PSD histogram overlay (current vs. previous runs),
   grind-setting trend chart (D50 vs. setting), and an optional target band
   (e.g., 400±50 μm). No separate numeric-delta panel.
4. **Explicit Session entity.** Hierarchy becomes Grinder → Burr Set → Session
   → Run. Calibration, target, bean, and the trend chart are scoped to the
   session.
5. **Auto-accept shots.** A shot analyzes straight to a result; detection
   review (erase/region tools) is available on demand in an inspect drawer,
   never a mandatory step.
6. **Capture paths:** drag-and-drop anywhere on the session screen, plus an
   optional watch folder that auto-imports new images.

## Section 1 — Navigation & Window Structure

One `QMainWindow`, two top-level modes hosted in a `QStackedWidget`:
**Session** and **Library**. Mode switch is a segmented control at top-left
with shortcuts `Cmd+1` / `Cmd+2`.

Removed from the current UI:

- The `QToolBar` and all its actions. Actions move into context (session
  header, library context menus, menu bar).
- `StepperBar` and `StepPanel`. The pipeline runs automatically; the one-time
  manual part is handled by the calibration sheet.
- The sidebar drop card and "+ New Analysis" button. The whole Session screen
  is a drop target.
- `AdvancedSettingsPanel` in the sidebar. Parameters move to the calibration
  sheet (session defaults) and the inspect drawer (per-run overrides).

The menu bar stays: File (New Session, Import Shot, Export), Help/About.

**Launch state:** if a session with `ended_at IS NULL` exists, open it in
Session mode; otherwise open Library mode with a prominent "Start Session"
button.

## Section 2 — Session Cockpit

Layout, top to bottom:

1. **Session header** (fixed ~64px): grinder · burr set · bean · target ·
   calibration chip (`✓ 21.4 pix/mm`; click to recalibrate) · watch-folder
   toggle · End Session button.
2. **Chart row** (dominant, horizontal splitter):
   - Left: PSD histogram. Current run solid; previous session runs as ghosted
     lines drawn from their stored `psd_json` snapshots; target band as a
     shaded vertical region. Matplotlib, alongside the existing
     `HistogramPanel` (which stays for library run detail).
   - Right: trend chart. X = grind setting (fallback: shot order), Y = D50
     with the span drawn as an error band; target band shaded horizontally.
3. **Shot rail** (fixed ~96px, horizontal scroll): one chip per run —
   thumbnail, grind setting, D50, hit/miss badge vs. target. Newest on the
   left. Click opens the inspect drawer. A shot being analyzed shows a spinner
   chip; a queued shot shows a queued chip.
4. **Drop hint footer** (thin): "Drop image anywhere · watching ~/AirDrop".

**Shot flow:** image arrives (drop or watch folder) → non-modal prompt chip
asks for the grind setting (pre-filled with the last value; Enter accepts) →
automatic pipeline: threshold → detect → statistics using session calibration
and parameters → run saved to the session → charts and rail update. No
confirmation step.

**Inspect drawer:** slides over the chart row (~80% height). Contains the
image viewer with detection overlay (reuses `ImageViewer`), erase and region
tools, per-run parameter overrides (stored in `runs.params_json`; NULL means
the session parameters apply), an editable grind-setting field, "Re-analyze",
and "Exclude from session". An excluded run stays in the rail grayed out and
is dropped from the trend and overlay.

**No-target sessions:** the target is optional. Without one, charts draw no
band and rail chips show no hit/miss badge; everything else behaves the same.

**Calibration sheet** (first shot of a session, and via the calibration chip):
modal sheet showing the image; the user draws a reference line, enters its
physical length, adjusts a threshold slider with a live thresholded-pixel
preview (full particle detection is too slow to run per slider tick). Saves
pixel scale and parameters to the session.

## Section 3 — Library Mode

Two panes: tree left, detail right.

**Tree** (reuses the existing `Sidebar` tree, with drop card and advanced
panel removed): All Samples · Favorites · Grinder → Burr Set → Session → Run.
Session node label: date · bean · target · run count. Context menus keep the
current actions, add "Resume Session" on session nodes (only the most recent
session per burr set is resumable), and implement Rename (currently stubbed).

**Detail pane by selection:**

- **Run** — read-only result: compact metrics row (D50, span, particles,
  quality), PSD chart, detection thumbnail, notes. "Open Inspect" button for
  erase/re-analyze.
- **Session** — summary: trend chart, all-runs PSD overlay, run table
  (setting, D50, span, hit/miss, excluded), bean/target/calibration info.
  "Resume Session" when it is the latest for its burr set.
- **Burr set** — sessions list plus a long-term drift chart (D50 at comparable
  settings across sessions, making burr wear visible). V1 may ship the
  sessions list only and stub the drift chart.
- **Grinder / All Samples / Favorites** — flat, sortable run table.

**Cross-session compare** (V1 optional): Cmd+click two sessions to overlay
their trends and PSDs. The design leaves room; no V1 commitment.

## Section 4 — Data Model

New table `sessions`:

| Column | Type | Notes |
|---|---|---|
| `id` | int PK | |
| `burr_set_id` | FK | |
| `started_at` | datetime | |
| `ended_at` | datetime, nullable | NULL = active |
| `bean` | str | |
| `notes` | str | |
| `target_d50_um` | float, nullable | target optional |
| `target_tolerance_um` | float, nullable | |
| `pixel_scale` | float | session calibration |
| `threshold` | float | |
| `params_json` | JSON | snapshot of remaining analysis params |
| `watch_folder` | str, nullable | |

Changes to `runs`:

- `session_id` FK, nullable — legacy runs keep NULL and still hang under
  their burr set.
- `excluded` bool, default false.
- `params_json` JSON, nullable — per-run parameter overrides set from the
  inspect drawer; NULL means the session parameters were used.
- `psd_json` JSON, nullable — binned mass-weighted PSD snapshot
  (`{"edges_um": [...], "mass_frac": [...]}`) captured at save time. Runs
  store only summary metrics otherwise; this snapshot is what lets the
  cockpit draw ghosted PSD curves for previous runs after a session is
  resumed, without re-running detection.
- `burr_set_id` is kept (denormalized) to simplify legacy data and queries.

Migration is additive only; no data rewrite.

Repository additions: `create_session`, `end_session`, `active_session`,
`list_sessions(burr_set)`, `session_runs(include_excluded=False)`.

## Section 5 — Controller & Pipeline

Core analysis modules are untouched (regression constraint).

- **`SessionController`** (new, `groundscope/qt/session_controller.py`): owns
  active-session state and wraps `QtAnalysisController` per shot.
  - API: `start_session(...)`, `resume_session(id)`, `end_session()`,
    `submit_shot(path)`, `set_grind_setting(value)`, `recalibrate()`,
    `exclude_run(id)`, `reanalyze_run(id, params)`.
  - Signals: `session_changed`, `shot_started`, `shot_finished(run)`,
    `shot_failed(path, error)`.
- **`submit_shot` pipeline:** load → apply session pixel scale and parameters
  → threshold → detect → statistics → save run (session id, grind setting) →
  emit. Runs on a worker thread (`QThreadPool` + signals); detection currently
  blocks the UI, which the dial-in loop cannot tolerate.
- **Watch folder:** `QFileSystemWatcher` on the session's `watch_folder`. A
  new file with an image suffix is debounced 500ms (file may still be
  writing), then submitted. Processed paths are remembered within the session
  to avoid re-triggering.
- **Queueing:** shots process serially. A drop while busy queues; the rail
  shows a queued chip.

## Section 6 — Errors & Edge Cases

- **Shot fails** (no particles, unreadable image): the rail chip enters an
  error state with the message as tooltip; clicking offers retry or opens the
  inspect drawer with manual tools. A failed shot never blocks the next one.
- **Shot arrives before calibration:** the first shot always routes to the
  calibration sheet. Cancelling discards the shot and leaves the session
  uncalibrated.
- **Watch folder disappears** (e.g., unmounted): the toggle flips off and the
  status bar reports it.
- **Grind-setting prompt dismissed:** the run saves with a NULL setting; the
  trend places it by shot order and the chip shows "?"; the value is editable
  later in the inspect drawer.
- **App quit mid-session:** the session stays active (`ended_at` NULL);
  relaunch resumes it per the launch rule.
- **Delete cascade:** deleting a session deletes its runs (confirmation
  dialog); deleting a burr set cascades to its sessions.

## Section 7 — Testing

- **Repository:** session CRUD, active-session lookup, cascades, excluded
  filtering, legacy runs with NULL `session_id`.
- **SessionController** (offscreen Qt, mocked worker): submit-shot happy path,
  failure path, queueing, calibration gating, watch-folder debounce (temp dir
  with a real `QFileSystemWatcher`).
- **UI smoke:** cockpit builds, mode switch works, rail updates on
  `shot_finished`, inspect drawer opens, library detail panes render for each
  node kind.
- **Regression:** the existing test suite (98 tests) must stay green; analysis
  modules are untouched. Any test edits follow the logging rules in
  `.claude/test-change-log.md`.

## Out of Scope (V1)

- Cross-session compare overlay (design accommodates it; not built).
- Burr-wear drift chart (sessions list ships; chart may be stubbed).
- macOS packaging changes.
- Continuity Camera / clipboard capture paths (drag-drop and watch folder
  only).
