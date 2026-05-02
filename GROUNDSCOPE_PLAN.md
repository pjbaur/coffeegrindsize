# Groundscope UI Redesign — Implementation Plan

> Tracking document. Check items as they ship. See `~/.claude/plans/create-a-thorough-detailed-robust-spark.md` for the original approved plan.

## Context

This fork modernizes the Coffee Grind Size Analyzer (originally Jonathan Gagné, 2018). The current UI is a single 3,222-line tkinter `coffeegrindsize_GUI` class in `coffeegrindsize/ui/app.py` — toolbar buttons, a 1000×750 image canvas, a gray stats sidebar, and free-form workflow. sv-ttk theming was added recently but the layout still looks circa 2018.

User supplied a mockup (`UI redesign suggestions/ChatGPT Groundscope with collections.png`) of "Groundscope":
- Left sidebar: persistent **Collections** tree (Grinder → Burr Set → Run) + drag-drop import
- Top center: 5-step pill stepper (Import → Scale → Detect → Review → Results)
- Center: large image preview with zoom controls + image-loaded status overlay
- Right: metric cards (Average Diameter D50, Uniformity Span D90/D10, Particles Detected, Quality Score with circular gauge), each with qualitative tag (Medium / Good)
- Bottom: embedded particle-size-distribution chart with Histogram / Cumulative tabs

User decisions:
- **Toolkit:** migrate tkinter → **PySide6/Qt** (full rewrite, replace wholesale)
- **Collections:** full **SQLite-backed persistence**
- **Stepper:** **visual only**, non-blocking
- **Metrics:** add D50/D90/D10/span, qualitative tags (espresso / filter / french-press), Quality Score 0–100 with gauge
- **Branding:** rename package + window + About to **Groundscope**, preserve Gagné attribution + MIT
- **Histogram:** embedded under image, with **Cumulative** tab
- **Drag-drop import** on main window + sidebar drop zone
- **Schema:** Grinder(name, notes) → BurrSet(name, install_date, rotation_count) → Run(image_path, grind_setting, dose, captured_at, notes, favorite, metrics, thumbnail). Images copied to app-data dir, DB stores paths.

---

## Phase A — Headless Core Extraction ✅

Decouple analysis pipeline from tkinter so it can drive any frontend.

- [x] **A1** Read current GUI methods to extract (`open_image`, `threshold_image`, `launch_psd`, `refresh_cluster_data`, `update_statistics`, `erase_clusters`, `create_histogram`, `psd_hist_from_data`)
- [x] **A2** Create `groundscope/core/state.py` — `AnalysisState` dataclass + `AnalysisParams`
- [x] **A3** Create `groundscope/core/controller.py` — `AnalysisController` with `load_image`, `set_region_polygon`, `apply_threshold`, `detect_particles`, `_refresh_cluster_arrays`, `erase_in_circle`, `compute_statistics`. Particle detection body byte-identical to legacy `launch_psd`.
- [x] **A4** Create `groundscope/core/metrics.py` — `DistributionMetrics`, `compute_distribution_metrics`, `distribution_tag`, `uniformity_tag`, `quality_score`
- [x] **A5** Extend `groundscope/config.py` — `D50_RANGES_UM`, `UNIFORMITY_SPAN_THRESHOLDS`, `QUALITY_WEIGHTS`, `QUALITY_BANDS`
- [x] **A6** ~~Refactor `coffeegrindsize_GUI` to delegate to controller~~ — Skipped: GUI dies in Phase G. Controller correctness proven via A7 snapshot test.
- [x] **A7** Refactor `tests/test_snapshot.py` — drives `AnalysisController`. Golden CSV bit-identical.
- [x] **A8** Add `tests/core/test_controller.py` (7 tests) + `tests/core/test_metrics.py` (7 tests)
- [x] **A9** Run full test suite (57 passed), append work-log, commit Phase A

---

## Phase B — Data Layer (Collections persistence) ✅

SQLite-backed Grinder/BurrSet/Run with file-system image storage. No UI yet.

- [x] **B1** Add deps: `SQLAlchemy>=2.0`, `platformdirs>=4`, `alembic>=1.13`. Configure setuptools to also include `groundscope*` package.
- [x] **B2** `groundscope/data/storage.py` — `app_data_dir()`, `images_dir()`, `thumbnails_dir()`, `copy_image_into_storage()`, `make_thumbnail()`. `GROUNDSCOPE_DATA_DIR` env override for tests.
- [x] **B3** `groundscope/data/models.py` — SQLAlchemy 2.0 typed models: `Grinder`, `BurrSet`, `Run` (full schema). ON DELETE CASCADE wired both at FK level and ORM relationships.
- [x] **B4** `groundscope/data/db.py` — `create_engine_for(path)`, `create_in_memory_engine()`, `init_schema(engine)`, `get_session_factory(engine)`, `session_scope()` context manager. SQLite `PRAGMA foreign_keys=ON` event listener (required for cascade deletes). Alembic deferred — schema via `metadata.create_all` for v1.
- [x] **B5** `groundscope/data/repository.py` — full CRUD for all three entities, `increment_rotations`, `toggle_favorite`, `search_runs` (LIKE on notes / grind_setting / parent grinder name). Update/delete on missing id raises `ValueError`.
- [x] **B6** `tests/data/test_storage.py` (7 tests) + `tests/data/test_repository.py` (16 tests) — in-memory SQLite, CRUD round-trips, cascade-delete (both Grinder→BurrSet→Run and BurrSet→Run), favorites toggle/list, rotation increment, search, error paths.
- [x] **B7** Run tests (80 passing, 0 failing), append work-log, commit Phase B

---

## Phase C — Qt Skeleton (empty themed window) ✅

Empty MainWindow lays out all five regions matching mockup. No analysis yet.

- [x] **C1** Add deps: `PySide6>=6.6`, `pytest-qt>=4`. (Drop `sv_ttk` deferred to Phase G.)
- [x] **C2** `groundscope/qt/theme.py` — palette constants (`#FAFAF7`, `#FFFFFF`, `#F5F2EE`, accent brown `#5C3A1E`, etc.), `apply(QApplication)` loads QSS + sets font
- [x] **C3** `resources/styles/groundscope.qss` — rounded 12px cards, brown buttons, hover/pressed, sidebar, stepper pills, scrollbar
- [x] **C4** `groundscope/qt/main_window.py` — `QMainWindow` with QToolBar (top), `QSplitter(Horizontal)` central widget: sidebar | center column (`QSplitter(Vertical)` of step-panel/image-viewer over histogram-panel) | right metric column. Status bar. Drops accepted.
- [x] **C5** Stub child widgets with correct placement, no behavior
- [x] **C6** `groundscope/qt/app.py` + `groundscope/__main__.py` — `python -m groundscope` launches
- [x] **C7** `tests/qt/test_smoke.py` — pytest-qt boots `MainWindow` (3 tests)
- [x] **C8** Run tests, log, commit Phase C

---

## Phase D — Image Viewer + Stepper + Step Panel

Center column functional. Image loads, displays, zooms, pans, draws overlays.

- [x] **D1** `groundscope/qt/widgets/image_viewer.py` — `QGraphicsView` + `QGraphicsScene`, `set_image(pil)`, zoom (ctrl+scroll, +/-, clamped 10–800%, zoom-toward-cursor), pan (middle-mouse, shift+drag), modes (`IDLE`/`SELECT_REFERENCE`/`SELECT_REGION`/`ERASE`), overlays (polygon, reference line, erase circle, cluster outlines), image-loaded chip
- [x] **D2** `groundscope/qt/widgets/stepper.py` — `StepperBar` paints 5 numbered pills, reflects `controller.state` (image loaded → step 1 done; pixel_scale set → 2 done; threshold applied → 3 active; etc.)
- [x] **D3** `groundscope/qt/widgets/step_panel.py` — left card: title "Step X of 5", drag-drop area, "Choose Image…" primary button, contextual instructions, "Image Tips" checklist
- [x] **D4** Drag-drop on main window — `dragEnterEvent` accepts image MIME, `dropEvent` calls `controller.load_image`
- [x] **D5** `controller.state_changed` Qt signal via `QObject` wrapper → all widgets refresh
- [x] **D6** Run tests, log, commit Phase D

---

## Phase E — Metric Cards + Histogram Panel

Right column + bottom histogram populated from controller.

- [ ] **E1** `groundscope/qt/widgets/metric_card.py` — base `MetricCard`; subclasses `DiameterCard`, `UniformityCard`, `ParticlesCard`, `QualityCard`
- [ ] **E2** `groundscope/qt/widgets/quality_gauge.py` — `QWidget` `paintEvent` arc 0–100%, accent brown over divider track, centered score + tag
- [ ] **E3** `groundscope/qt/widgets/histogram_panel.py` — embeds `FigureCanvasQTAgg`, `QTabBar` Histogram/Cumulative, download-PNG button
- [ ] **E4** Move histogram-figure logic from legacy `create_histogram` into `controller.build_histogram_figure(state, options)`
- [ ] **E5** Cumulative tab — step plot of `np.cumsum(weights) / sum(weights)` vs diameter
- [ ] **E6** Wire `controller.statistics_changed` → cards + histogram refresh
- [ ] **E7** Tests: gauge render smoke; metrics already covered by core tests
- [ ] **E8** Run tests, log, commit Phase E

---

## Phase F — Sidebar (Collections) + Run Lifecycle

Full collections feature wired end-to-end.

- [ ] **F1** `groundscope/qt/widgets/sidebar.py` — "+ New Analysis" button, "All Samples"/"Favorites" smart entries, `QTreeView` over repository, right-click context menus, drag-drop card, "Advanced Settings" disclosure → expand `AdvancedSettingsPanel`
- [ ] **F2** Dialogs: `new_grinder.py`, `new_burr_set.py`, `new_run.py`
- [ ] **F3** Save flow — after `compute_statistics`, "Save Report…" toolbar opens NewRunDialog (or update existing). Saves via `repository.create_run`, copies image, generates thumbnail
- [ ] **F4** Open run — double-click in tree → load image + restore state from DB
- [ ] **F5** `tests/qt/test_sidebar.py` smoke test
- [ ] **F6** Run tests, log, commit Phase F

---

## Phase G — Branding, Polish, Cutover

Rename to Groundscope, delete old tkinter code, polish.

- [ ] **G1** `pyproject.toml` — `name = "groundscope"`, entry `groundscope = "groundscope.qt.app:main"`, version bump
- [ ] **G2** Move `coffeegrindsize/{analysis,io,config,utils,models}` → `groundscope/`
- [ ] **G3** Delete `coffeegrindsize/ui/app.py` and tkinter-only paths
- [ ] **G4** Drop `sv-ttk` dep
- [ ] **G5** Update `tests/conftest.py` + remaining tests to import from `groundscope.*`
- [ ] **G6** Update window title, About dialog (preserve "Originally by Jonathan Gagné, MIT 2018"), README, `CLAUDE.md`, `IMPLEMENTATION_PLAN.md`
- [ ] **G7** Manual visual pass against mockup screenshot
- [ ] **G8** macOS `.app` packaging — replace stale `App/` with PyInstaller spec or `briefcase` config _(optional; flag as follow-up if time-boxed)_
- [ ] **G9** Run tests, log, commit Phase G, tag

---

## Out of Scope (this plan)

- Sparklines on metric cards (need historical-data UX design)
- Strict wizard-mode gating (user picked visual-only stepper)
- macOS code-signing / notarization (follow-up after packaging)
- Cumulative comparison overlay across two datasets (current comparison feature kept, polish later)
- i18n / localization
- Auto-update mechanism

---

## Reusable Existing Functions (no rewrite)

- `coffeegrindsize.analysis.threshold_image_data` — blue-channel thresholding
- `coffeegrindsize.analysis.quick_cluster` — particle clustering
- `coffeegrindsize.analysis.compute_particle_statistics` — base stats (extend in `core/metrics.py`, do not duplicate)
- `coffeegrindsize.analysis.points_along_polygon` — region boundary
- `coffeegrindsize.analysis.attainable_mass_simulate`, `ey_simulate` — extraction physics
- `coffeegrindsize.io.csv_io.build_clusters_dataframe`, `build_stats_dataframe`, `load_clusters_dataframe` — CSV I/O
- `coffeegrindsize.utils.lighter` — color helper for histogram error bars
- `coffeegrindsize.config.*` — defaults
- Existing matplotlib `psd_hist_from_data` logic (lines 2300–2522) — extract verbatim into `controller.build_histogram_figure` in Phase E

---

## Verification Gates

Per phase before commit:
- **A:** ✅ `pytest tests/test_snapshot.py` passes, golden CSV bit-identical. ✅ `pytest tests/core/` passes. ✅ Old tkinter app still launches.
- **B:** `pytest tests/data/` passes — CRUD, cascades, favorites.
- **C:** `python -m groundscope` opens window matching mockup layout. `pytest tests/qt/test_smoke.py` passes.
- **D:** Drop image → loads. Zoom/pan/reference-line/region-polygon/erase work. Stepper updates as state advances.
- **E:** Pipeline on synthetic image → all four metric cards populate. Histogram + Cumulative tabs render.
- **F:** Create grinder → burr set → run via UI; reopen app → tree state persists. Favorites filter works.
- **G:** Full `pytest` green. `python -m groundscope` is default. About shows Groundscope + Gagné attribution.

---

## Risks (live)

- **Golden snapshot drift during controller extraction.** _Mitigation:_ Phase A keeps detection loop byte-identical. Verified via `tests/test_snapshot.py` — passing.
- **Matplotlib backend swap (TkAgg → QtAgg).** Different pixel rendering; golden CSV unaffected (numbers, not pixels).
- **Cross-platform Qt packaging.** Deferred to G8.
