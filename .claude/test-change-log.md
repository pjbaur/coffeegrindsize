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

---

[2026-07-22 15:40] - Test Change: tests/qt/test_cockpit.py — `view.refresh()` setup calls, and the
status-message assertion in `test_discarded_shot_renders_as_discarded_not_error`

### Original Behavior
Two distinct edits, both in tests added earlier in this same phase (commit `6956edfb`):

1. **Ten setup calls to `view.refresh()`** relied on `SessionView.refresh()` defaulting to
   `rebuild_rail=True`, i.e. on a bare `refresh()` repopulating the shot rail from persisted runs.
   After the 6c-review fix M4 flipped that default to `False`, those calls no longer built any
   chips, so `test_chip_clicked_opens_the_drawer_for_that_run` and
   `test_un_excluding_a_run_restores_it_to_the_charts` failed with `KeyError` on `rail._chips`.
2. **`test_discarded_shot_renders_as_discarded_not_error`** asserted
   `any(MARKER in message for message in messages)` on a straight line immediately after
   `controller.end_session()`, because the discard status message was emitted synchronously.

### Change Made
1. Introduced a named helper and routed all ten call sites through it
   (`tests/qt/test_cockpit.py`):
   ```python
   def _repopulate(view: SessionView) -> None:
       """Put the session's persisted runs on screen, as a real session change would. ..."""
       view.refresh(rebuild_rail=True)
   ```
   Before: `view.refresh()` — After: `_repopulate(view)`. No assertion was touched.
2. Before: `assert any(MARKER in message ...)` directly after `end_session()`.
   After: `qtbot.waitUntil(lambda: bool(messages) and bool(finished), timeout=15000)` first, then
   the same assertion, with `finished` collecting `shot_finished`. The trailing
   `qtbot.waitSignal(shot_finished)` block was folded into that same `waitUntil` (waiting for the
   signal *after* a `waitUntil` that already spins the loop made it wait for a second emission
   that never comes).

### Justification
Fixing the tests, not hiding a bug — in both cases the *production requirement changed* under
them, as directed by the 6c review:

1. M4: `refresh()` rebuilding the rail by default is destructive (`ShotRail.set_runs` clears every
   chip, including the path-keyed ones for shots still queued or in flight, which have no run row
   to be rebuilt from). Only a genuine session change should pay that. The tests were using
   `refresh()` as a stand-in for "the session's runs are now on screen", which in production is a
   `session_changed` rebuild — so the helper makes them express what they always meant, and the
   name documents it. The *assertions* are unchanged, so what each test verifies is identical.
2. M3: the discard status message is now deliberately batched onto the next event-loop turn so a
   burst of N discards reports once with a count instead of N times into a status bar that only
   shows the last. A synchronous assertion cannot observe a deliberately-deferred emission.

### Risk Assessment
Low, and specifically checked rather than assumed:
- Both changed behaviours were **mutation-checked**: reverting M4's default to `True` fails
  `test_a_drawer_write_during_an_in_flight_shot_leaves_the_analyzing_chip_alone`; removing M3's
  aggregation fails `test_many_discarded_shots_report_once_with_a_count`. Neither test passes
  vacuously.
- The `_repopulate` rename cannot mask a regression: every test still asserts the same rail/chart
  content it did before, and the *new* default (`rebuild_rail=False`) is itself now covered by a
  test that would have caught the old behaviour.
- Scenario that could newly go untested: a caller relying on a bare `refresh()` to rebuild the
  rail. Covered — `_on_session_changed` is the sole such caller and passes `rebuild_rail=True`
  explicitly, asserted by `test_resumed_session_repopulates_header_charts_and_rail` and
  `test_ending_the_session_clears_to_an_inactive_cockpit`.
- The `waitUntil` uses a 15s budget and waits on both pending conditions together, so it cannot
  become order-dependent or flaky on a slow machine.

### Linked Code Changes
- `groundscope/qt/session_view.py`: `refresh(..., rebuild_rail=False)` default flip; new
  `_repaint_chip`; `_on_shot_failed` discard batching + `_flush_discard_notice`.
- `groundscope/qt/widgets/shot_rail.py`: new `update_run(run)` — the targeted repaint that makes
  `rebuild_rail=False` viable for the per-run write paths.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None. Three tests were *added* alongside these edits (`..._drawer_write_during_an_in_flight_shot...`,
  `..._many_discarded_shots_report_once_with_a_count`, `..._a_single_discarded_shot_still_reports_its_own_reason`)
  so the newly-specified behaviour is pinned rather than merely accommodated.

---

[2026-07-22 18:20] - Test Change: exclude/reanalyze signal waits + migration column assertions

### Original Behavior
1. `tests/qt/test_session_controller.py::test_exclude_run_marks_excluded` and
   `::test_reanalyze_run_updates_metrics` each wrapped their call in
   `qtbot.waitSignal(controller.session_changed, ...)`. After Phase 7a.3 those methods emit
   `run_changed(run_id)` instead, so the waits would time out.
2. `tests/data/test_sessions.py::test_ensure_schema_idempotent_and_adds_columns` and
   `::test_ensure_schema_migrates_genuine_legacy_db` asserted the migrated column set as
   `{"session_id", "excluded", "params_json", "psd_json"}`. Both passed; neither knew about the
   new `edited` column.

### Change Made
1. `tests/qt/test_session_controller.py`: `waitSignal(controller.session_changed, ...)` →
   `waitSignal(controller.run_changed, ...)` in both tests. Assertions untouched — both still
   verify exactly the same persisted outcome (`session_runs` excluded/included counts; reloaded
   `params_json`/`n_particles`/`psd_json`).
2. `tests/data/test_sessions.py`: added `"edited"` to both asserted column sets, and extended the
   legacy-DB test's `SELECT` to read `edited` back, asserting `edited == 0` — i.e. the ALTER's
   `DEFAULT 0` actually backfilled the pre-existing row.

### Justification
Fixing the tests, not hiding a bug — the production requirement changed under (1) as directed by
the 7a brief, and (2) is a strengthening, not a relaxation.

1. Task 7a.3 splits `run_changed` out of `session_changed` deliberately: `session_changed` now
   means only "a different session is active (or none)", because that is the only claim that
   justifies the cockpit's destructive rail rebuild. These two tests were using `session_changed`
   purely as "the operation finished and announced itself"; `run_changed` is that announcement
   now. The signal being waited on is the *only* edit.
2. `edited` is NOT NULL, unlike `session_id`. A migrated legacy row with NULL there would be
   unreadable through the ORM, so the new assertion covers a failure mode the old column set
   could not express.

### Risk Assessment
- Could (1) hide a bug? No, and it was checked rather than assumed: a separate NEW test,
  `test_run_level_edits_emit_run_changed_and_never_session_changed`, asserts that all five
  run-level methods emit `run_changed` and that `session_changed` fires zero times — so a
  regression that re-emitted `session_changed` fails loudly instead of quietly satisfying a
  relaxed wait. Mutation-checked: making `_set_run_excluded` emit `session_changed` again fails
  `test_excluding_a_run_while_a_shot_is_in_flight_leaves_the_analyzing_chip_intact` (and only
  that test), with the `ShotRail.mark_finished: no in-flight chip` warning in the captured log —
  the exact downstream symptom.
- Could (2) hide a bug? It can only reveal more: mutation-checked by dropping the `edited` entry
  from `_NEW_RUN_COLUMNS`, which fails both migration tests.
- Newly untested scenario: none. `session_changed` remains covered by
  `test_session_changed_updates_header_and_target`,
  `test_ending_the_session_clears_to_an_inactive_cockpit`,
  `test_switching_sessions_drops_the_overlay_cache_but_excluding_a_run_does_not` and the resume
  tests.

### Linked Code Changes
- `groundscope/qt/session_controller.py`: `run_changed = Signal(int)`; `exclude_run`,
  `include_run`, `set_run_grind_setting`, `apply_run_edit`, `reanalyze_run` emit it instead of
  `session_changed`.
- `groundscope/data/db.py`: `("edited", "edited BOOLEAN NOT NULL DEFAULT 0")` in
  `_NEW_RUN_COLUMNS`; `groundscope/data/models.py`: `Run.edited`.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None. 21 tests were added alongside these edits, including one per changed behaviour.

---

[2026-07-22 19:40] - Test Change: single-discard message expectation

### Original Behavior
`tests/qt/test_cockpit.py::test_a_single_discarded_shot_still_reports_its_own_reason` asserted
`messages == [f"Session ended; {QUEUED_SHOT_DISCARDED_MARKER}"]` — i.e. that a lone discard is
reported with the controller's per-path *reason* string, verbatim.

### Change Made
Before: `assert messages == [f"Session ended; {QUEUED_SHOT_DISCARDED_MARKER}"]`
After:  `assert messages == ["Session ended; 1 queued shot discarded"]`
File: `tests/qt/test_cockpit.py`.

### Justification
7a review finding I-6. Task 7a.4's goal was to stop the *view* reasoning about the controller's
reason-string format. The first pass only removed the parsing half (`reason.split(";")[0]`) and
left the producing half: `_on_shots_discarded`'s singular branch rebuilt
`f"{cause}; {QUEUED_SHOT_DISCARDED_MARKER}"`, which is exactly the string `_discard_queued` had
already composed for `shot_failed`. Both sides would have had to move together on any format
change. The view now formats one message uniformly from the count it was given
(`f"{cause}; {count} queued {noun} discarded"`), and no longer references the marker constant at
all in this path. The assertion changed because the *message* changed, by design; the test still
pins "one discarded shot produces exactly one status message naming its cause".

### Risk Assessment
- Could this hide a bug? No. The assertion is still an exact-equality on the full message list, so
  it is no weaker than before — it pins a different, deliberately chosen string. A regression that
  dropped the count, the cause, or the message entirely still fails.
- The marker constant remains covered where it actually matters: `ShotRail.mark_failed`'s
  discarded-vs-error classification (`test_shot_rail_mark_failed_discarded_reason_yields_discarded_not_error`),
  the view's per-file-error suppression, and
  `test_discard_reasons_carry_the_shared_marker_the_rail_classifies_on`, which asserts the
  producer side directly against the constant. None of those were touched.
- Newly untested: nothing. The plural branch keeps `test_many_discarded_shots_report_once_with_a_count`.

### Linked Code Changes
- `groundscope/qt/session_view.py`: `_on_shots_discarded` now builds one message from `len(paths)`
  with a singular/plural noun, and defers it via `QTimer.singleShot` (review I-1, separate fix).

### Decision
- ✅ Valid test correction

### Follow-up Required
- None. Five tests were added in the same pass pinning the review's other findings.

---

[2026-07-22 21:10] - Test Change: none required — removed-affordance audit (Phase 7b-1)

### Original Behavior
Phase 7b-1's brief (spec §1/§3) removes three sidebar affordances: the "+ New Analysis" button,
the embedded `ImportDropCard`, and the "Advanced Settings" disclosure + `AdvancedSettingsPanel`,
along with their signals (`new_analysis_requested`, `image_dropped`, `advanced_settings_changed`).
The brief required checking for tests asserting on these before touching anything, and logging
either the migration or the deletion.

### Change Made
None. `grep -rln` for `new_analysis_requested|image_dropped|advanced_settings_changed|
advanced_button|advanced_panel|drop_card|ImportDropCard|AdvancedSettingsPanel|
new_analysis_button` across `tests/` and `groundscope/` returned matches only inside
`groundscope/qt/main_window.py` and `groundscope/qt/widgets/sidebar.py` themselves — the two
files being edited. No test in the suite (`tests/qt/test_sidebar.py` or elsewhere) asserted on
any of these symbols, so there was nothing to migrate and nothing to delete. A new test,
`test_removed_affordances_are_gone` (`tests/qt/test_sidebar.py`), was added to cover the gap
going forward (asserts the attributes and signals are absent and `findChildren(QPushButton)` /
`findChildren(QToolButton)` are empty on a fresh `Sidebar()`).

### Justification
Confirmed by search before editing, per the brief's "check first" instruction. Recorded here so
review does not have to re-derive that the affordance removal had no existing-test blast radius.

### Risk Assessment
- Could this hide a bug? No test was touched, so nothing was weakened. The new test is strictly
  additive coverage.

### Linked Code Changes
- `groundscope/qt/widgets/sidebar.py`: `new_analysis_button`, `drop_card`, `advanced_button`,
  `advanced_panel`, `ImportDropCard`, `AdvancedSettingsPanel`, and the three signals removed.
- `groundscope/qt/main_window.py`: the four connections into those signals, `_choose_image`, and
  `_apply_advanced_settings` removed.

### Decision
- ✅ Valid test correction (no-op — nothing needed changing)

### Follow-up Required
- None.

---

[2026-07-22 22:05] - Test Change: `test_active_session_carries_a_dynamic_property_not_a_hardcoded_color`

### Original Behavior
Committed in `87f351bb` (Phase 7b-1). Built two sessions, called `set_collections`, then asserted
`sidebar.tree.indexWidget(item.index()).property("sessionActive")` was `True`/`False` — checking
a Qt dynamic property on a `QLabel` that `set_collections` attached to each session row via
`tree.setIndexWidget()`.

### Change Made
Renamed to `test_active_session_carries_a_data_role_not_a_hardcoded_color`. Replaced the
`indexWidget(...).property("sessionActive")` assertions with
`item.data(NODE_ACTIVE_ROLE)` and `item.font().bold()` on the `QStandardItem` directly (no widget
involved). File: `tests/qt/test_sidebar.py`.

### Justification
Review of `87f351bb` (`task-7b1-review.md`, Important #1) found and empirically confirmed a real
resource leak: `QStandardItemModel.clear()` (called at the top of every `set_collections()`, which
`_refresh_sidebar()` runs from 7 `MainWindow` call sites — startup, new grinder/burr-set/run,
delete, rename, run-saved) does not release widgets attached via `setIndexWidget()`. Reviewer's
repro: 3 rebuilds of a 3-row tree left 9 live, orphaned `QLabel`s under the tree's viewport, 0
released — every collection-mutating action leaked every session row currently on screen. The fix
(`groundscope/qt/widgets/sidebar.py`, `_mark_active_session`) stops attaching a widget per row at
all; the "active" look is now a data role (`NODE_ACTIVE_ROLE`) plus `QStandardItem.setFont`/
`setForeground` driven from `theme.SUCCESS`, set directly on the item at construction, with no
lifecycle to leak. The old test's assertions describe a mechanism (index-widget + Qt property)
that no longer exists after the fix, so the test has to change along with the implementation it
was pinning — this is the CLAUDE.md "requirement changed" / "the test is testing removed
mechanics" case, not a weakening. The replacement asserts the same two facts the original did
(active session marked, ended session not) via the new mechanism, and is not looser: it adds a
`font().bold()` check the original didn't have.

### Risk Assessment
- Could this hide a bug? No. The new assertions are for the identical two states
  (active / not-active) the old ones checked, on the same two fixture sessions, and add an
  assertion (bold font) rather than dropping one. Nothing about "does the active session look
  different" became untestable — it's tested through the item now instead of a widget because
  that's what the fixed code actually does.
- Mutation-checked the surrounding fix, not just this one test: reintroduced
  `tree.setIndexWidget(session_item.index(), QLabel(...))` into the post-fix `set_collections`
  and reran the suite — the new regression test below (not this one) caught it immediately
  (3 orphaned `QLabel`s found after 3 rebuilds); this renamed test would not have caught the leak
  either before or after, since it only ever inspected one rebuild's state, consistent with the
  reviewer's finding that no single-rebuild test could catch it.
- New test added in the same commit closes the actual gap: `test_repeated_set_collections_does_not_leak_child_widgets`
  calls `set_collections` 3 times on one `Sidebar` instance and asserts
  `tree.viewport().findChildren(QLabel) == []`. Confirmed this fails against the leaking
  implementation (reintroduced it temporarily, reran, got the `AssertionError` with 3 orphaned
  labels) and passes against the fix.

### Linked Code Changes
- `groundscope/qt/widgets/sidebar.py`: removed `_session_row_widget` and the
  `tree.setIndexWidget(...)` call in `set_collections`; added `NODE_ACTIVE_ROLE` and
  `_mark_active_session`.
- `resources/styles/groundscope.qss`: removed the now-dead `QLabel#SessionRow` /
  `QLabel#SessionRow[sessionActive="true"]` rules.
- `tests/qt/test_sidebar.py`: also added `test_repeated_set_collections_does_not_leak_child_widgets`
  (new regression test), `test_resume_action_stays_enabled_for_an_ended_but_newest_session`,
  `test_session_label_target_without_tolerance_omits_the_plus_minus`, and
  `test_session_label_singular_shot_count` — the other three gaps from the same review.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.
