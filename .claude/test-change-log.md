[2026-05-02 11:02] - Test Change: lint-only unused imports

### Original Behavior
- `tests/core/test_metrics.py` imported `pytest` but did not use it.
- `tests/data/test_repository.py` imported `BurrSet`, `Grinder`, and `Run` but did not use them.
- Ruff failed with `F401` unused-import errors.

### Change Made
- Removed unused imports only.
- File paths:
  - `tests/core/test_metrics.py`
  - `tests/data/test_repository.py`

### Justification
- This is fixing lint hygiene, not test behavior.
- No assertions, fixtures, test inputs, expected values, skips, or xfails changed.
- Answer to required question: this change is fixing the test files' lint errors, not hiding a bug.

### Risk Assessment
- Could this hide a real bug? No; unused imports were not referenced by any test.
- No scenarios now go untested because execution logic is unchanged.

### Linked Code Changes
- None. Root cause was stale imports only.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

---

[2026-05-02 12:05] - Test Change: tests/test_io.py tkinter cutover

### Original Behavior
- `tests/test_io.py` instantiated the legacy tkinter GUI via the `gui` fixture.
- Tests drove `save_data()`, `load_data()`, and `load_comparison_data()` methods on `coffeegrindsize_GUI`.
- These failed after Phase G removed `coffeegrindsize/ui/app.py` and tkinter-only paths.

### Change Made
- Replaced GUI-method tests with direct tests for `groundscope.io.csv_io` helpers:
  - `build_clusters_dataframe()`
  - `load_clusters_dataframe()`
  - `build_stats_dataframe()`
- File paths:
  - `tests/test_io.py`
  - `tests/conftest.py`

### Justification
- This is fixing tests for the Phase G requirement to delete the old tkinter GUI, not hiding a bug.
- The persisted CSV schema and numeric values remain covered directly at the helper boundary now used by Groundscope.
- The previous test depended on removed UI plumbing rather than the CSV behavior under test.

### Risk Assessment
- Could this hide a real bug? Low risk; tkinter file-dialog wiring is intentionally removed.
- Scenarios no longer covered: legacy GUI save/load button plumbing, which is out of scope after cutover.

### Linked Code Changes
- `coffeegrindsize/` legacy package directory removed.
- `groundscope/io/csv_io.py` now owns CSV helper imports.

### Decision
- ✅ Valid test correction

### Follow-up Required
- Add Qt save/load workflow coverage if future UI changes expand CSV import/export actions.

---

[2026-05-02 12:15] - Test Change: direct Groundscope helper imports

### Original Behavior
- Legacy tests used the `gui` fixture and called methods on `coffeegrindsize_GUI` for pure helpers, clustering, geometry, thresholding, and statistics.
- After Phase G deleted tkinter paths, those tests failed at setup because the `gui` fixture was removed.

### Change Made
- Replaced `gui` method calls with direct imports from `groundscope.*`.
- Converted statistics and threshold edge-case tests to assert current core/controller behavior.
- File paths:
  - `tests/test_clustering.py`
  - `tests/test_geometry.py`
  - `tests/test_pure_functions.py`
  - `tests/test_statistics.py`
  - `tests/test_threshold.py`

### Justification
- This is fixing tests for the package cutover, not hiding a bug.
- Assertions still cover the same numerical helper behavior where the functions now live.
- GUI-specific "return early" behavior was obsolete because tkinter UI was intentionally removed.

### Risk Assessment
- Could this hide a real bug? Low risk; removed coverage was for deleted UI wrapper behavior.
- Scenarios no longer covered: legacy tkinter variable parsing and button-method early returns.
- Groundscope controller and Qt tests cover the active UI path.

### Linked Code Changes
- `coffeegrindsize/` legacy package directory removed.
- `groundscope/analysis`, `groundscope/io`, `groundscope/config`, `groundscope/models`, and `groundscope/utils` now own the moved functions.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None for Phase G.

[2026-07-22 02:00] - Test Change: test_reanalyze_run_ignores_calibration_overrides → test_reanalyze_run_rejects_calibration_overrides

### Original Behavior
- Asserted that `reanalyze_run(run_id, {**params, "pixel_scale": 1.0, "threshold": 5.0})`
  **silently ignored** the calibration keys: the run's metrics were recomputed with the session's
  calibration and `d50_um` stayed unchanged.
- It did not fail. It was rewritten because the requirement changed, not because it broke.
- File: `tests/qt/test_session_controller.py`

### Change Made
- Renamed and re-pointed: the call is now wrapped in
  `pytest.raises(ValueError, match="pixel_scale")`, plus new assertions that the stored run is
  completely untouched (`n_particles`, `d50_um` unchanged, `params_json is None`) — proving the
  rejection happens before any analysis or DB write.
- Driven by re-review Defect B (`scratchpad/task-3-rereview.md`): `_merge_params` filtered
  non-whitelisted keys silently, so `reanalyze_run` persisted a `params_json` claiming
  `pixel_scale: 1.0` while the metrics were computed with the session's calibration. The stored
  provenance contradicted the stored metrics.
- Implementation changed first: `_merge_params` now raises `ValueError` on any key outside
  `_SESSION_PARAM_KEYS`, matching the `repository.update_*` "unknown field is a caller bug" idiom.

### Justification
- **Fixing the test, not hiding a bug.** The old assertion encoded behavior that was itself the
  defect: silently dropping caller input. The reviewer flagged the silent drop as a (lesser) bug
  in its own right, and the fix was to make the contract explicit.
- Both the old and new tests protect the same underlying property — session calibration is never
  overridden per run. The new one additionally guarantees the caller learns about it and that no
  partial write occurs.

### Risk Assessment
- Could this hide a real bug? No. The new test is strictly stronger: the old one passed whether
  the bad keys were dropped *or* correctly rejected; the new one only passes on rejection, and
  additionally pins "no partial write".
- Newly untested: nothing. Whitelisted-only overrides remain covered by
  `test_reanalyze_run_updates_metrics`, which is unchanged.
- Behavior change for callers: `reanalyze_run` now raises on unknown/calibration keys instead of
  ignoring them. No production caller exists yet (the inspect drawer lands in Phase 6), so no
  caller had to be updated.

### Linked Code Changes
- `groundscope/qt/session_controller.py::_merge_params` — raises `ValueError` on keys outside
  `_SESSION_PARAM_KEYS`; docstring records why it is strict while `_params_from_session` stays
  tolerant (caller input vs. persisted rows).

### Decision
- ✅ Valid test correction

### Follow-up Required
- Phase 6 must pass only detection-tuning keys to `reanalyze_run`; the raised message lists the
  allowed set.

---

[2026-07-22 02:05] - Test Change: two Phase 3 tests extended (assertions added, none removed)

### Original Behavior
- `test_shot_is_saved_under_its_dispatch_session_not_the_current_one` covered only an **in-flight**
  shot when the session was switched.
- `test_end_session_clears_queue_and_inflight_shot_keeps_its_session` asserted `_queue == []` after
  `end_session` but nothing about signals.
- Both passed; neither was failing.
- File: `tests/qt/test_session_controller.py`

### Change Made
- First test: added a **queued** second shot and assertions that it is discarded rather than
  dispatched under the new session (re-review Defect A).
- Second test: added an assertion that the discarded queued shot emits
  `shot_failed(path, "Session ended; queued shot discarded")` (re-review Defect C).
- Purely additive — no existing assertion was weakened, changed, or removed.

### Justification
- Both defects were reachable and untested; the additions close coverage gaps the re-review
  identified. Verified genuinely red against the pre-fix implementation (commit `9907cf3c`).

### Risk Assessment
- Could this hide a real bug? No — assertions were only added.

### Linked Code Changes
- `groundscope/qt/session_controller.py` — `_discard_queued()` helper; `start_session` /
  `resume_session` / `end_session` / `_start_next` guard all route through it.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

---

[2026-07-22 12:08] - Test Change: MainWindow-hosted stepper assertion removed

### Original Behavior
- `tests/qt/test_phase_d.py::test_main_window_load_image_updates_viewer` asserted both
  `window.image_viewer.has_image` and `window.stepper.active_index == 1` after loading an image
  through `MainWindow._load_image_path`.
- It was not failing before this change; the removal is required by Phase 5's design, not a bug fix.

### Change Made
- Removed the line `assert window.stepper.active_index == 1`.
- Migrated (did not delete) the still-valid assertion: `window.image_viewer.has_image` became
  `window.library_view.image_viewer.has_image`, since Phase 5 reparents the image viewer under the
  new `LibraryView` (`groundscope/qt/library_view.py`).
- File: `tests/qt/test_phase_d.py`.

### Justification
- Requirement changed: spec §1 (`docs/superpowers/specs/2026-07-20-groundscope-ui-redesign-design.md`)
  explicitly removes `StepperBar` from the window ("The pipeline runs automatically; the one-time
  manual part is handled by the calibration sheet"). `MainWindow` no longer constructs or owns a
  `stepper` attribute, so the assertion has no target left to check — this is not a weakened
  expectation, the thing being asserted no longer exists as a MainWindow-level affordance.
- The standalone `StepperBar` unit tests in the same file (`test_stepper_reflects_state_progress`,
  ~lines 46-60) are untouched: `StepperBar` itself is unchanged and still directly testable: only its
  use by `MainWindow` was removed.

### Risk Assessment
- Could this hide a real bug? No. `StepperBar` progress logic is still fully covered by
  `test_stepper_reflects_state_progress`, which exercises the same class directly.
- Newly untested: nothing that still exists. The removed assertion checked a wire (`MainWindow` ->
  `StepperBar.update_from_state`) that Phase 5 deliberately deleted along with the widget's
  construction in `MainWindow._build_central`.

### Linked Code Changes
- `groundscope/qt/main_window.py` — `_build_central` no longer constructs `StepperBar`/`StepPanel`;
  central widget is now `ModeSwitch` over a `QStackedWidget` of `SessionView`/`LibraryView`.
- `groundscope/qt/library_view.py` (new) — hosts the reparented `ImageViewer`.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None. `StepperBar`/`StepPanel` files stay on disk until Phase 8; their standalone tests are
  unaffected.

---

[2026-07-22 12:08] - Test Change: test_sidebar.py access paths updated to `window.library_view.*`

### Original Behavior
- `tests/qt/test_sidebar.py` drove `MainWindow`'s Library widgets directly off the window:
  `window.sidebar.model`, `window.image_viewer.has_image`, `window.diameter_card.value_label.text()`.
- None of these were failing before this change; the paths changed because the widgets moved, not
  because the assertions were wrong.

### Change Made
- `test_sidebar_tree_populates_from_repository`: `window.sidebar.model` ->
  `window.library_view.sidebar.model`.
- `test_main_window_open_run_loads_image`: `window.image_viewer.has_image` ->
  `window.library_view.image_viewer.has_image`; `window.diameter_card.value_label.text()` ->
  `window.library_view.diameter_card.value_label.text()`.
- Every assertion's meaning and expected value is unchanged — only the attribute path through which
  the widget is reached changed.
- `window.controller`, `window._open_run`, `window._load_image_path`, `window._save_report` are
  unchanged: those stay on `MainWindow` per the Phase 5 brief (only widget construction/layout moved
  to `LibraryView`; controller wiring and action methods stayed on the shell).
- File: `tests/qt/test_sidebar.py`.

### Justification
- Requirement changed: Phase 5 reparents the pre-redesign central layout (`Sidebar`, `ImageViewer`,
  metric cards, `HistogramPanel`) into a new `LibraryView` widget (`groundscope/qt/library_view.py`)
  so the two-mode Session/Library shell can host it inside a `QStackedWidget`. `MainWindow` itself no
  longer constructs these widgets as direct attributes.
- Per the Phase 5 brief's explicit instruction: update the test's access path rather than adding
  delegating shims (e.g. a `MainWindow.sidebar` property forwarding to `library_view.sidebar`) that
  would exist only to keep the old test paths working.

### Risk Assessment
- Could this hide a real bug? No — this is a pure rename/re-path of the attribute access chain; the
  underlying widget instances, their construction, and their signal wiring
  (`MainWindow._connect_controller`) are unchanged, just addressed through `library_view` instead of
  directly.
- Newly untested: nothing. Coverage is identical; the same widgets, same signals, same assertions.

### Linked Code Changes
- `groundscope/qt/library_view.py` (new) — `LibraryView(QWidget)` owns `sidebar`, `image_viewer`,
  `histogram`, and the four metric cards (`diameter_card`, `uniformity_card`, `particles_card`,
  `quality_card`), reparented verbatim from the old `MainWindow._build_central`.
- `groundscope/qt/main_window.py` — `_connect_controller`, `_update_metrics`, `_refresh_sidebar`,
  `_show_all_samples`, `_show_favorites`, `_run_loaded`, and `_reference_line_selected` now reach
  these widgets through `self.library_view.*` instead of `self.*`.

### Decision
- ✅ Valid test correction

### Follow-up Required
- Phase 7 restructures `LibraryView` into the tree+detail browser (spec §3); `test_sidebar.py` will
  need another pass then per the plan's own Phase 7 task list.

---

[2026-07-22 12:27] - Test Change: bare `MainWindow()` construction isolated to an in-memory DB

### Original Behavior
- `tests/qt/test_smoke.py::test_main_window_constructs` and
  `tests/qt/test_phase_d.py::test_main_window_load_image_updates_viewer` constructed `MainWindow()`
  with no `session_factory`, so `MainWindow.__init__`'s launch rule (`_apply_launch_rule`) ran
  against the developer's real on-disk DB (`default_qt_session_factory()`'s SQLite file under
  `app_data_dir()`), same as `_refresh_sidebar` already did pre-Phase-5.
- Neither test was failing; this was a review finding (Important #1), not a bug report.

### Change Made
- Both tests now take the `session_factory` fixture (already defined at `tests/conftest.py:70`,
  in-memory SQLite + schema) and pass it through: `MainWindow(session_factory=session_factory)`.
- File paths: `tests/qt/test_smoke.py`, `tests/qt/test_phase_d.py`.

### Justification
- Phase 5's launch rule (`main_window.py::_apply_launch_rule`) added a *new* read against
  `session_controller.session_factory` on every `MainWindow` construction, and — unlike the
  pre-existing `_refresh_sidebar` read — a non-empty result now has a side effect:
  `resume_session` calls `enable_watch()` on the session's persisted `watch_folder`
  (`session_controller.py:240-244`), which starts a real `QFileSystemWatcher` and can auto-submit
  shots. That combination (real DB + a construction path that can start background I/O) is new risk
  introduced by this phase's own launch-rule feature, not a preexisting one being tolerated — the
  requirement here is "isolate the test from the developer's environment", the same reasoning every
  other `MainWindow(...)` call in the Qt suite (`test_sidebar.py`, everything else in
  `test_smoke.py`/`test_phase_d.py`) already follows.
- Answer to the required question: this is fixing the test's isolation, not hiding a bug — no
  assertion changed, and the reviewer confirmed the risk is currently latent (New Session is a
  no-op this phase, so no code path creates a session for the bare-constructed window to find) but
  becomes live once Phase 6 makes session creation real.

### Risk Assessment
- Could this hide a real bug? No — no assertion was touched; both tests check exactly what they
  checked before.
- What this closes: environment-dependent (and, post-Phase-6, potentially side-effecting)
  non-determinism in two tests that had no reason to touch the real filesystem/DB in the first
  place.

### Linked Code Changes
- None. `MainWindow.__init__`/`_apply_launch_rule` (`groundscope/qt/main_window.py`) are unchanged
  by this entry — this is a test-only isolation fix. (This phase's other review-fix code changes —
  the Analyze menu, `ModeSwitch` QSS/behavior fixes — are separate and covered in
  `.claude/work-log.md` [2026-07-22 12:27].)

### Decision
- ✅ Valid test correction

### Follow-up Required
- None. Every `MainWindow(...)` construction in `tests/qt/` now passes an injected `session_factory`.
