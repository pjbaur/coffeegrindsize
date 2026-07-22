# Session Cockpit Redesign — Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan phase-by-phase. Tasks use checkbox
> (`- [ ]`) syntax. Each phase ends with a verification gate and a commit.

**Spec:** `docs/superpowers/specs/2026-07-20-groundscope-ui-redesign-design.md`

**Goal:** Replace the three-paradigm Qt UI with a two-mode (Session / Library) cockpit
optimized for the dial-in loop: shoot → auto-analyze → compare → adjust → repeat.

**Architecture:** New `Session` entity (Grinder → Burr Set → Session → Run). A
`SessionController` owns active-session state, runs the analysis pipeline on a worker
thread per shot, and persists each run with a binned PSD snapshot. The window becomes a
`QStackedWidget` of a Session cockpit and a Library browser. Core analysis modules are
untouched (regression constraint); the existing `QtAnalysisController` + `update_from_state`
seam is reused, not replaced.

**Tech Stack:** PySide6/Qt, SQLAlchemy 2.0 + SQLite, matplotlib (QtAgg), numpy, Pillow.

## Global Constraints

- **Core analysis untouched.** No edits to `groundscope/analysis/*` or the clustering loop
  in `core/controller.py`. The golden snapshot (`tests/test_snapshot.py`) must stay bit-identical.
- **Regression:** the full existing suite (98 tests) stays green. Any test edit is logged in
  `.claude/test-change-log.md` per the CLAUDE.md rules.
- **Migration is additive only.** New `sessions` table + new nullable `runs` columns.
  Existing rows and legacy runs (NULL `session_id`) keep working. Reach existing DBs via a
  lightweight idempotent `ensure_schema()` (create_all + `ALTER TABLE ... ADD COLUMN`), not Alembic.
- **Attribution preserved.** About dialog keeps "Originally by Jonathan Gagné, MIT 2018."
- **Python 3.10+.** No dark theme required (theme is one-shot at startup).
- **Work log:** append a `.claude/work-log.md` entry at the end of every phase, referencing the phase.

## File-Structure Overview

New files:
- `groundscope/qt/session_controller.py` — `SessionController(QObject)`, `AnalysisWorker(QRunnable)`.
- `groundscope/qt/widgets/session_header.py`, `session_psd_chart.py`, `trend_chart.py`,
  `shot_rail.py`, `inspect_drawer.py`.
- `groundscope/qt/widgets/mode_switch.py` — segmented Session/Library control.
- `groundscope/qt/dialogs/calibration_sheet.py`, `new_session.py`.
- `groundscope/qt/library_view.py` — two-pane tree+detail Library mode.
- `groundscope/qt/session_view.py` — cockpit assembly (header/charts/rail/footer/drawer).
- `groundscope/core/psd.py` — headless `psd_snapshot(state) -> dict | None`.
- `tests/conftest.py` additions (shared in-memory DB + data-dir fixtures), `tests/data/test_sessions.py`,
  `tests/core/test_psd.py`, `tests/qt/test_session_controller.py`, `tests/qt/test_watch_folder.py`,
  `tests/qt/test_cockpit.py`, `tests/qt/test_library.py`.

Modified files:
- `groundscope/data/models.py` — new `Session` model; new `Run` columns.
- `groundscope/data/db.py` — `ensure_schema()`.
- `groundscope/data/repository.py` — session CRUD + `session_runs`, run session/exclude helpers.
- `groundscope/qt/run_lifecycle.py` — persist `psd_json`, `session_id`, `excluded`; extend dataclasses.
- `groundscope/qt/main_window.py` — becomes the shell (QStackedWidget + mode switch + menus);
  toolbar/stepper/step-panel removed.
- `groundscope/qt/widgets/sidebar.py` — strip `ImportDropCard` + `AdvancedSettingsPanel`; add Resume/Rename.
- `resources/styles/groundscope.qss` — cockpit chrome (header chips, rail, drawer, mode switch).

Removed (Phase 8): `widgets/stepper.py`, `widgets/step_panel.py`, `ImportDropCard`,
`AdvancedSettingsPanel`, the toolbar, and the duplicate mime helper in `sidebar.py`.

---

## Phase 1 — Data Layer

Add the `Session` model, extend `runs`, provide additive migration, and session repository CRUD.

**Files:** `groundscope/data/models.py`, `db.py`, `repository.py`; `tests/conftest.py`,
`tests/data/test_sessions.py`.

- [ ] **1.1** Add `Session` model to `models.py`, mirroring `BurrSet` style (explicit types,
  explicit `nullable=`, `_utcnow` default, cascade in both directions). JSON via
  `from sqlalchemy import JSON` (SQLite stores as TEXT; no existing precedent — this is new).

```python
class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    burr_set_id: Mapped[int] = mapped_column(
        ForeignKey("burr_sets.id", ondelete="CASCADE"), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    bean: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    target_d50_um: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    target_tolerance_um: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pixel_scale: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    threshold: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    params_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    watch_folder: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    burr_set: Mapped["BurrSet"] = relationship(back_populates="sessions")
    runs: Mapped[list["Run"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", passive_deletes=True)
```
  Add `sessions` collection to `BurrSet` (cascade, passive_deletes). NOTE: deleting a burr set
  must still cascade to its runs *and* its sessions — keep the existing `BurrSet.runs` cascade.

- [ ] **1.2** Add nullable columns to `Run`: `session_id` (`ForeignKey("sessions.id", ondelete="CASCADE")`,
  nullable, index), `excluded` (`Mapped[bool]`, default False, index), `params_json` (JSON, nullable),
  `psd_json` (JSON, nullable). Add `session: Mapped[Optional["Session"]] = relationship(back_populates="runs")`.
  `ondelete="CASCADE"` matches the existing `BurrSet→Run` convention and spec §6 ("deleting a session
  deletes its runs"); legacy runs (NULL `session_id`) belong to no session and are unaffected by any
  session delete, so they survive.

- [ ] **1.3** `db.py`: add `ensure_schema(engine)` — additive migration for existing DBs.

```python
_NEW_RUN_COLUMNS = [
    ("session_id", "session_id INTEGER REFERENCES sessions(id) ON DELETE CASCADE"),
    ("excluded", "excluded BOOLEAN NOT NULL DEFAULT 0"),
    ("params_json", "params_json JSON"),
    ("psd_json", "psd_json JSON"),
]
# Note: SQLite permits a REFERENCES clause in ALTER TABLE ADD COLUMN; on existing DBs
# only new rows get FK enforcement. App-layer delete uses ORM delete-orphan regardless,
# so cascade semantics hold either way.

def ensure_schema(engine: Engine) -> None:
    Base.metadata.create_all(engine)  # creates sessions table on existing DBs
    with engine.begin() as conn:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(runs)")}
        for name, ddl in _NEW_RUN_COLUMNS:
            if name not in cols:
                conn.exec_driver_sql(f"ALTER TABLE runs ADD COLUMN {ddl}")
```
  Keep `init_schema` (fresh-DB path) as-is; `ensure_schema` is the new startup entry point.

- [ ] **1.4** `repository.py`: add session functions in the module's flush-not-commit,
  get-or-`ValueError`, allow-set style; append to `__all__`.
  - `create_session(session, burr_set_id, *, bean=None, notes=None, target_d50_um=None, target_tolerance_um=None, pixel_scale=None, threshold=None, params_json=None, watch_folder=None) -> Session`
  - `get_session(session, session_id) -> Session | None`
  - `end_session(session, session_id) -> Session` — set `ended_at=_utcnow()`, raise if missing.
  - `active_session(session, burr_set_id) -> Session | None` — `where(ended_at.is_(None))`, newest first.
  - `active_session_any(session) -> Session | None` — global newest active (launch rule).
  - `list_sessions(session, burr_set_id) -> list[Session]` — ordered `started_at.desc()`.
  - `update_session(session, session_id, **fields) -> Session` — allow-set of session columns.
  - `session_runs(session, session_id, *, include_excluded=False) -> list[Run]` —
    filter `Run.session_id == id`, exclude `Run.excluded` unless asked, order `captured_at.desc()`.
  - Run helpers: extend `_RUN_FIELDS` allow-set with `session_id, excluded, params_json, psd_json`
    so `create_run`/`update_run` accept them; add `set_run_excluded(session, run_id, value) -> Run`.

- [ ] **1.5** Promote shared fixtures into `tests/conftest.py` (none exist today): an
  `engine`/`session_factory` pair over `create_in_memory_engine()` + `ensure_schema`, and a
  `data_dir` fixture that `monkeypatch.setenv(storage.ENV_OVERRIDE, tmp_path)`. Do NOT remove the
  per-file fixtures other tests rely on unless you migrate them (log any such edit).

- [ ] **1.6** Write `tests/data/test_sessions.py` mirroring `test_repository.py` style: session CRUD,
  `active_session` returns newest un-ended, `end_session` sets `ended_at`, `session_runs` excluded
  filtering, legacy run with NULL `session_id` still lists under its burr set, delete-session cascades
  runs (delete-orphan), delete-burr-set cascades sessions. Include an `ensure_schema`-on-legacy-DB test:
  build a DB with only the old `runs` shape, run `ensure_schema`, assert new columns exist via `PRAGMA table_info`.

**Gate:** `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/data/ -v` green; full suite still green.
Commit `feat(data): sessions table + additive runs migration`.

---

## Phase 2 — PSD Snapshot + Save Path

Persist a binned mass-weighted PSD per run and thread session/exclusion fields through save.

**Files:** `groundscope/core/psd.py` (new), `groundscope/qt/run_lifecycle.py`;
`tests/core/test_psd.py`.

- [ ] **2.1** `core/psd.py`: headless snapshot reusing the existing histogram internals
  (`_histogram_data`, `_histogram_bins` are module-level in `core/controller.py`). Pure numpy,
  thread-safe (safe to call from the worker), no matplotlib Figure.

```python
import numpy as np
from groundscope.core.controller import HistogramOptions, _histogram_data, _histogram_bins

def psd_snapshot(state) -> dict | None:
    """Binned mass-weighted PSD: {"edges_um": [...N+1...], "mass_frac": [...N...]} or None."""
    opts = HistogramOptions(histogram_type="Mass vs Diameter", x_log=True)
    data, weights, _xl, _yl, inflate = _histogram_data(state, opts)   # data in mm
    finite = np.isfinite(data) & np.isfinite(weights)
    data, weights = data[finite], weights[finite]
    if data.size == 0 or float(np.nansum(weights)) <= 0:
        return None
    bins = _histogram_bins(data, opts, inflate)                       # mm edges
    norm = weights / np.nansum(weights)
    mass_frac, edges = np.histogram(data, bins=bins, weights=norm)
    return {"edges_um": (edges * 1000.0).tolist(), "mass_frac": mass_frac.tolist()}
```
  (Importing the underscore helpers from `core.controller` is allowed — it does not modify the core.)

- [ ] **2.2** `run_lifecycle.py`: in `run_metrics_payload`, add `"psd_json": psd_snapshot(state)`.
  Extend `save_current_run` signature with `session_id: int | None = None`, `excluded: bool = False`,
  `params_json: dict | None = None`, and include them in the payload (the None-stripping filter already
  drops absent ones; `excluded=False` is fine to store). Add `psd_json`, `session_id`, `excluded`,
  `params_json` fields to the `SavedRun`/`LoadedRun` dataclasses and to
  `_saved_run_from_model`/`_loaded_run_from_model`.

- [ ] **2.3** Point the schema entry point at the migration: change `default_qt_session_factory()`
  to call `ensure_schema(engine)` instead of `init_schema(engine)`.

- [ ] **2.4** `tests/core/test_psd.py`: build a state via the existing `test_metrics` helper (hand-set
  `nclusters` + `clusters_*` + `params.pixel_scale`), assert `len(edges_um) == len(mass_frac) + 1`,
  `mass_frac` sums to ≈1.0, edges are ascending µm; assert `psd_snapshot` returns None for an empty state.

**Gate:** `pytest tests/core/ tests/data/` green; full suite green. Commit
`feat(core): persist mass-weighted PSD snapshot per run`.

---

## Phase 3 — Worker Thread + SessionController

Move detection off the UI thread and add the session orchestrator.

**Files:** `groundscope/qt/session_controller.py` (new); `tests/qt/test_session_controller.py`.

- [ ] **3.1** `AnalysisWorker(QRunnable)` wrapping the pipeline for one shot. It owns its own
  `AnalysisController` (fresh per shot; core state is not thread-shared) and emits results via a
  `QObject` signals holder (`QRunnable` cannot own signals directly).

```python
class _WorkerSignals(QObject):
    finished = Signal(object, object)   # (state, psd_json)
    failed = Signal(str)                # error message

class AnalysisWorker(QRunnable):
    def __init__(self, image_path, pixel_scale, params):
        super().__init__(); self.signals = _WorkerSignals(); ...
    def run(self):
        try:
            ctrl = AnalysisController()
            ctrl.load_image(self.image_path)
            ctrl.state.params = self.params           # session params (incl. pixel_scale)
            ctrl.apply_threshold(); ctrl.detect_particles()
            if not ctrl.state.nclusters:
                self.signals.failed.emit("No particles detected"); return
            self.signals.finished.emit(ctrl.state, psd_snapshot(ctrl.state))
        except Exception as exc:                       # ControllerError, OSError, ...
            self.signals.failed.emit(str(exc))
```
  Matplotlib/Qt-widget calls must NOT happen here — only numpy/PIL/core. Figure building stays on
  the main thread (Phase 6).

- [ ] **3.2** `SessionController(QObject)` — owns active-session row + a serial shot queue over a
  single-thread `QThreadPool` (`setMaxThreadCount(1)` → spec's "shots process serially").
  - Signals: `session_changed = Signal(object)`, `shot_started = Signal(str)`,
    `shot_finished = Signal(object)` (a `SavedRun`), `shot_failed = Signal(str, str)` (path, error),
    `shot_queued = Signal(str)`.
  - API: `start_session(burr_set_id, *, bean, target_d50_um, target_tolerance_um, watch_folder)`,
    `resume_session(session_id)`, `end_session()`, `submit_shot(path)`, `set_grind_setting(value)`
    (pending-prompt value for the next/last shot), `recalibrate(pixel_scale, threshold, params_json)`,
    `exclude_run(run_id)`, `reanalyze_run(run_id, params_json)`.
  - State: `active_session`, `_pixel_scale`, `_params`, `_pending_setting`, `_queue: list[str]`,
    `_busy: bool`, `_processed: set[str]` (watch-folder dedup).
  - `submit_shot`: if the session is uncalibrated (`pixel_scale is None`), do NOT enqueue — emit a
    signal that routes the first shot to the calibration sheet (Phase 6 wires this). Otherwise enqueue;
    if idle, start; else emit `shot_queued`.
  - On worker `finished`: `save_current_run(..., session_id=active.id, grind_setting=_pending_setting,
    psd_json=..., params_json=per-run override or None)` on the DB thread via `run_lifecycle`, emit
    `shot_finished(SavedRun)`, then drain the next queued path. On `failed`: emit `shot_failed`, drain next.

- [ ] **3.3** `tests/qt/test_session_controller.py` (offscreen). Use a real `QThreadPool` but a tiny
  synthetic image so detection is fast; `qtbot.waitSignal(ctrl.shot_finished)`. Cover: happy path
  writes a run with `session_id` + `psd_json`; failure path emits `shot_failed` and does not block the
  next shot; a shot submitted while busy emits `shot_queued` then later `shot_finished`; submit before
  calibration routes to the calibration signal instead of enqueuing.

**Gate:** `pytest tests/qt/test_session_controller.py` green; full suite green. Commit
`feat(qt): SessionController with off-thread shot pipeline`.

---

## Phase 4 — Watch Folder

Auto-import images dropped into a watched directory.

**Files:** `groundscope/qt/session_controller.py` (extend); `tests/qt/test_watch_folder.py`.

- [ ] **4.1** In `SessionController`, add a `QFileSystemWatcher` on `active_session.watch_folder`.
  On `directoryChanged`, diff the directory listing against `_processed ∪ current-known`, filter by
  image suffix (reuse the suffix set from `qt/controller.py`), and for each new file start a
  single-shot `QTimer` (500 ms) before `submit_shot` (the file may still be writing). Add each
  submitted path to `_processed`. `enable_watch(folder)` / `disable_watch()` toggle the watcher.

- [ ] **4.2** Watch-folder-disappears: if the path no longer exists on `directoryChanged`, call
  `disable_watch()` and emit a status signal (Phase 5 wires it to the status bar); flip the header toggle off.

- [ ] **4.3** `tests/qt/test_watch_folder.py`: real `QFileSystemWatcher` on a `tmp_path`; copy a
  synthetic image in; `qtbot.waitSignal(ctrl.shot_finished, timeout=3000)`; assert the same file
  landing twice does not double-submit (dedup via `_processed`).

**Gate:** `pytest tests/qt/test_watch_folder.py` green; full suite green. Commit
`feat(qt): watch-folder auto-import with debounce`.

---

## Phase 5 — Navigation Shell

Convert `MainWindow` to a two-mode shell. No cockpit content yet (stub the two views).

**Files:** `groundscope/qt/main_window.py`, `groundscope/qt/widgets/mode_switch.py` (new);
`tests/qt/test_smoke.py` (extend, log any edit).

> **Deviation from this section's text (per team-lead brief):** stubbing *both* views would have
> redded the suite from here until Phase 7. `LibraryView` (`groundscope/qt/library_view.py`) instead
> reparents the pre-redesign central layout (`Sidebar`, `ImageViewer`, metric cards,
> `HistogramPanel`) intact; only `SessionView` (`groundscope/qt/session_view.py`) is stubbed this
> phase. Phase 7 still restructures `LibraryView` into the tree+detail browser per spec §3. See
> `.claude/work-log.md` [2026-07-22 12:08] for the full rationale.

- [x] **5.1** `mode_switch.py`: `ModeSwitch(QWidget)` segmented Session/Library control, signal
  `mode_changed = Signal(int)` (0=Session, 1=Library). Style via QSS (Phase 8 polish).

- [x] **5.2** `MainWindow`: remove the `QToolBar` and its actions; remove `StepperBar`/`StepPanel`
  from the layout. Central widget becomes a `QVBoxLayout` of `ModeSwitch` (top-left) over a
  `QStackedWidget` holding `SessionView` (index 0) and `LibraryView` (index 1) — both stubbed now,
  filled in Phases 6–7. Wire `ModeSwitch.mode_changed` → `stack.setCurrentIndex`. Add shortcuts
  `Cmd+1`/`Cmd+2` (`QKeySequence("Ctrl+1")`; Qt maps Ctrl→Cmd on macOS).

- [x] **5.3** Menu bar: keep File (New Session, Import Shot, Export) and Help/About (About keeps the
  Gagné attribution). New Session opens `NewSessionDialog` (Phase 6). Import Shot forwards to the
  active `SessionController.submit_shot` via file dialog.
  *(New Session / Export are no-op status-bar placeholders this phase — `NewSessionDialog` doesn't
  exist until Phase 6 and no export code exists yet to wire; Import Shot and Save Report are fully
  wired.)*

- [x] **5.4** Launch rule: on startup, `active_session_any(session)` — if present, `resume_session` and
  show Session mode; else show Library mode. (Library's "Start Session" button lands in Phase 7; a
  temporary button is fine now.)

- [x] **5.5** Extend `tests/qt/test_smoke.py`: window builds, title is "Groundscope", mode switch
  toggles the stacked index, no toolbar exists. If existing smoke assertions referenced the toolbar/
  stepper, update them and log in `.claude/test-change-log.md` (requirement changed: those widgets are removed).

**Gate:** `pytest tests/qt/test_smoke.py` green; `python -m groundscope` opens the two-mode shell.
Commit `feat(qt): two-mode Session/Library shell`.

**Status: complete.** `pytest tests/qt/ -v` → 46 passed; full suite → 153 passed (148 baseline + 5 new
smoke tests); golden snapshot intact; `ruff check .` / `ruff format --check` clean.

---

## Phase 6 — Session Cockpit

Build the cockpit inside `SessionView`. Reuses `ImageViewer`; adds header, two charts, rail,
grind prompt, calibration sheet, inspect drawer.

**Files:** `groundscope/qt/session_view.py`, `widgets/session_header.py`, `widgets/session_psd_chart.py`,
`widgets/trend_chart.py`, `widgets/shot_rail.py`, `widgets/inspect_drawer.py`,
`dialogs/calibration_sheet.py`, `dialogs/new_session.py`; `tests/qt/test_cockpit.py`.

- [x] **6.1** `NewSessionDialog` (mirror `new_burr_set.py`): pick grinder+burr set, optional bean,
  optional target D50 µm + tolerance, optional watch folder. `values()`/`payload()` → `start_session`.
  (Phase 6a: `values()` shipped; `payload()` deferred to 6c, which owns `start_session` wiring.)

- [x] **6.2** `SessionHeader(QWidget)` fixed ~64px: grinder · burr set · bean · target · calibration
  chip (`✓ 21.4 pix/mm`, click → recalibrate), watch-folder toggle, End Session button. Signals:
  `recalibrate_requested()`, `watch_toggled(bool)`, `end_session_requested()`. `update_from_session(session)`.
  (Phase 6a)

- [x] **6.3** `SessionPsdChart(QFrame)` — matplotlib `FigureCanvasQTAgg` drawing overlaid PSD curves
  from stored `psd_json` (current run solid; previous session runs ghosted; optional target band as a
  shaded vertical region at `target_d50_um ± tolerance`). This is a NEW widget; the existing
  `HistogramPanel` is untouched and stays for Library run detail. `set_runs(runs, target)` where each
  run carries `psd_json`; step/line plot per curve from `{edges_um, mass_frac}`. (Phase 6a)

- [x] **6.4** `TrendChart(QFrame)` — matplotlib. X = grind setting (numeric parse; fallback = shot
  order for NULL/unparseable), Y = D50 µm with span drawn as an error band; target band shaded
  horizontally. Excluded runs omitted. `set_runs(runs, target)`. (Phase 6a)

- [x] **6.5** `ShotRail(QWidget)` fixed ~96px, horizontal scroll (`QScrollArea`). One `ShotChip` per
  run, newest left: thumbnail, grind setting, D50, hit/miss badge vs target (no badge when target is
  None). Chip states: normal, analyzing (spinner), queued, error (message tooltip; click → retry or
  open inspect). Excluded chips render grayed. Signals: `chip_clicked(int)`, `retry_requested(str)`.
  `add_pending(path)`, `mark_finished(SavedRun)`, `mark_failed(path, error)`.

- [x] **6.6** `CalibrationSheet(QDialog)` modal: shows the image (reuse `ImageViewer` in
  `SELECT_REFERENCE` mode), user draws a reference line, enters physical length → pixel scale; a
  threshold slider drives a **thresholded-pixel preview** (call `AnalysisController.apply_threshold`
  and show `state.img_threshold` — cheap; do NOT run `detect_particles` per tick). `values()` →
  `(pixel_scale, threshold, params_json)` → `recalibrate` / session defaults. Cancel discards the shot
  and leaves the session uncalibrated (spec §6).

- [x] **6.7** `InspectDrawer(QWidget)` sliding overlay (~80% height over the chart row). Reuses
  `ImageViewer` with detection overlay + erase/region tools; per-run parameter overrides (persisted to
  `runs.params_json`; NULL ⇒ session params); editable grind-setting field; "Re-analyze"
  (→ `reanalyze_run`); "Exclude from session" (→ `exclude_run`, chip greys, dropped from trend+overlay).

- [x] **6.8** `SessionView` assembly + wiring: header / `QSplitter(Horizontal)` of PSD|Trend / rail /
  thin drop-hint footer ("Drop image anywhere · watching ~/AirDrop"). `setAcceptDrops(True)`; drop →
  `SessionController.submit_shot`. On image arrival, a non-modal grind-setting prompt chip (pre-filled
  last value; Enter accepts; dismiss ⇒ NULL setting, chip shows "?", editable later). First-shot /
  uncalibrated route → `CalibrationSheet`. Connect `shot_started/queued/finished/failed` →
  rail + charts refresh; `shot_finished` also refreshes both charts via `session_runs(...)`.

- [x] **6.9** `tests/qt/test_cockpit.py` (offscreen, in-memory DB, `data_dir` fixture): cockpit builds;
  a `shot_finished` emission adds a rail chip and redraws charts; inspect drawer opens on chip click;
  excluding a run greys its chip and drops it from `TrendChart.set_runs`; no-target session draws no
  band and no hit/miss badge.

**Gate:** `pytest tests/qt/test_cockpit.py` green; full suite green. Manual: start a session, drop an
image, confirm auto-analyze → chart + rail update. Commit `feat(qt): session cockpit`.

**Status: complete.** Shipped in three dispatches — 6a (presentation widgets), 6b (interactive
widgets), 6c (assembly + wiring). `pytest tests/qt/ -v` → 154 passed; full suite → 261 passed
(210 baseline + 51 new); `ruff check .` clean; golden snapshot intact; `groundscope/core` and
`groundscope/analysis` diff empty.

---

## Phase 7 — Library Mode

Two-pane browser reusing the existing tree and detail widgets.

**Files:** `groundscope/qt/library_view.py` (new), `widgets/sidebar.py` (strip); `tests/qt/test_library.py`,
`tests/qt/test_sidebar.py` (update, log edits).

- [ ] **7.1** `sidebar.py`: remove `ImportDropCard` and `AdvancedSettingsPanel` from `Sidebar`
  composition and the `+ New Analysis` button; keep the tree, `set_collections`, `set_run_list`,
  selection signals, context menus. Add a `Session` tree level under Burr Set (label: date · bean ·
  target · run count). Add "Resume Session" context action on session nodes (enabled only for the most
  recent session per burr set). Implement `rename_requested` end-to-end (currently stubbed):
  `repository.update_*` name for grinder/burr set/session.

- [ ] **7.2** `LibraryView(QWidget)`: `QSplitter(Horizontal)` of the stripped `Sidebar` (left) and a
  detail stack (right) that swaps by selected node kind:
  - Run — read-only: compact metrics row (reuse metric-card values or a plain row), `HistogramPanel`
    for its PSD, detection thumbnail, notes, "Open Inspect".
  - Session — trend chart + all-runs PSD overlay (reuse `TrendChart`/`SessionPsdChart`) + run table
    (setting, D50, span, hit/miss, excluded) + bean/target/calibration; "Resume Session" when latest.
  - Burr set — sessions list (drift chart stubbed per spec Out-of-Scope).
  - Grinder / All Samples / Favorites — flat sortable run table (`QTableView`).
  - "Start Session" button when there is no active session (launch-rule entry).

- [ ] **7.3** Delete cascades (spec §6): deleting a session confirms then deletes its runs
  (delete-orphan); deleting a burr set cascades to sessions. Wire confirmation dialogs in
  `_delete_collection_item`.

- [ ] **7.4** `tests/qt/test_library.py`: seed grinder→burr set→session→run in-memory; each detail pane
  renders for its node kind; Resume Session emits/resumes; Rename updates the DB. Update
  `tests/qt/test_sidebar.py` for the removed drop card / advanced panel and log the edits (requirement
  changed: those affordances were removed by design).

**Gate:** `pytest tests/qt/test_library.py tests/qt/test_sidebar.py` green; full suite green. Commit
`feat(qt): library mode with session detail panes`.

---

## Phase 8 — Cleanup, Polish, Regression

- [ ] **8.1** Delete dead widgets/paths: `widgets/stepper.py`, `widgets/step_panel.py`, `ImportDropCard`,
  `AdvancedSettingsPanel`, and the duplicate `_first_image_path_from_mime` in `sidebar.py` (use the one
  in `qt/controller.py`). Remove now-orphaned tests (`tests/qt/test_phase_d.py`/`test_phase_e.py` cover
  stepper/step-panel behavior — migrate the still-relevant assertions, delete the obsolete, log all edits).
- [ ] **8.2** `resources/styles/groundscope.qss`: add selectors for mode switch, session header chips,
  rail chip states (normal/analyzing/queued/error/excluded), inspect drawer, calibration sheet. Reuse
  existing object names (`Card`, `Heading`, `Subheading`, `MetricTag`) where possible.
- [ ] **8.3** Full sweep: `uv run --extra dev ruff check .`; `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -v`.
  All green (98 baseline + new tests). `git diff --check`.
- [ ] **8.4** Update `CLAUDE.md`/`GROUNDSCOPE_PLAN.md` notes, append the final `.claude/work-log.md`
  entry, commit `refactor(qt): remove legacy wizard UI + polish cockpit`, tag `v3.0.0`.

**Gate:** full suite green; `python -m groundscope` launches the cockpit by default; About shows
Groundscope + Gagné attribution.

---

## Verification (end-to-end)

1. Fresh DB: `python -m groundscope` → Library mode, "Start Session".
2. Start a session with a target; drop the first image → calibration sheet → set scale/threshold →
   subsequent drops auto-analyze; rail + PSD overlay + trend update; grind-prompt chip pre-fills last value.
3. Enable a watch folder; drop a file in via Finder → auto-imports once (no double-trigger).
4. Open inspect on a chip → erase a particle → Re-analyze; Exclude → chip greys, drops from trend.
5. Quit mid-session; relaunch → resumes the active session (launch rule).
6. Library: select Session node → trend + overlay + run table; select legacy run (NULL session_id) →
   still renders under its burr set. Rename a grinder → persists.
7. Existing-DB upgrade: point at a pre-redesign `groundscope.db`; `ensure_schema` adds columns; old
   runs load unchanged.
8. `pytest` full suite green; `tests/test_snapshot.py` bit-identical (core untouched).

## Spec Coverage Map

§1 Navigation → Phase 5 · §2 Cockpit → Phase 6 · §3 Library → Phase 7 · §4 Data model → Phases 1–2 ·
§5 Controller/pipeline/watch/queue → Phases 3–4 · §6 Errors/edge cases → 3.2, 4.2, 6.6, 6.8, 7.3 ·
§7 Testing → per-phase gates + Phase 8 regression. Out-of-scope (cross-session compare, burr-wear
drift chart, packaging, Continuity Camera) intentionally not built (drift chart stubbed in 7.2).
