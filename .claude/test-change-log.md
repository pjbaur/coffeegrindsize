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

---

[2026-07-22 17:26] - Test Change: test_main_window_load_image_updates_viewer (deleted)

### Original Behavior
Asserted that `MainWindow._load_image_path(path)` put the image into
`window.library_view.image_viewer` (`.has_image` True). It failed after Phase 7b-2 because
neither `_load_image_path` nor `LibraryView.image_viewer` exists any more.

### Change Made
Deleted from `tests/qt/test_phase_d.py`. Replaced in the same file by
`test_phase_5_analyze_bridge_is_retired`, which asserts the whole removed surface is gone
(`MainWindow.controller`, `threshold_action`, `detect_action`, `_load_image_path`,
`_save_report`; `LibraryView.image_viewer`/`histogram`/`metric_cards`/`diameter_card`; menu bar
== File + Help).

### Justification
Task 7b-2.4 retires the Phase-5 Analyze bridge, of which `_load_image_path` and the
`QtAnalysisController`-driven image viewer were the two halves. The behaviour under test was
deliberately removed by the design (spec §1 removes the toolbar/manual pipeline; spec §2 gives
the Session screen sole ownership of image intake), so this is the "requirements changed" case,
not a failing assertion being silenced. The still-valid part — "an image handed to the window
ends up somewhere useful" — is now asserted by
`tests/qt/test_cockpit.py::test_import_shot_in_library_mode_switches_to_the_cockpit` and
`test_import_shot_with_no_active_session_stays_put_and_says_why`.

### Risk Assessment
- Could this hide a real bug? No. `ImageViewer.set_image`/`has_image` is still covered directly
  by `test_image_viewer_sets_image_and_mode` in the same file, and the viewer's live consumers
  (`InspectDrawer`, `CalibrationSheet`) are covered by `tests/qt/test_cockpit*.py`.
- What might go untested? Nothing: the deleted assertion was about a code path that no longer
  exists, and its removal is now pinned positively by `test_phase_5_analyze_bridge_is_retired`
  (a test that fails if anyone reintroduces the bridge).

### Linked Code Changes
- `groundscope/qt/main_window.py`: removed `_load_image_path`, `QtAnalysisController` ownership.
- `groundscope/qt/library_view.py`: rewritten as tree + detail panes.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

---

[2026-07-22 17:26] - Test Change: test_analyze_menu_actions_run_threshold_and_detect (deleted)

### Original Behavior
Loaded an image via `_load_image_path`, then triggered `window.threshold_action` and
`window.detect_action` and asserted `state.img_threshold` / `state.nclusters` were populated.
It failed because the Analyze menu and both actions were removed.

### Change Made
Deleted from `tests/qt/test_phase_d.py`; the removal itself is pinned by
`test_phase_5_analyze_bridge_is_retired` (same file).

### Justification
Phase 5 added Analyze ▸ Threshold/Detect explicitly as a temporary bridge "for reassessment once
Session mode and the inspect drawer ship". Both have shipped, and 7b-2.4 retires the bridge.
Crucially the workflow this test exercised was already **non-functional end to end**: the
Library workspace had no way to set a pixel scale after Phase 5 removed `StepPanel` (the only
widget that ever put `ImageViewer` into `SELECT_REFERENCE`), and `MainWindow`'s
`_reference_line_selected` was a stub that only wrote a status message — so a manually
thresholded+detected image raised `ValueError("State missing cluster axes or pixel_scale")` on
save. This test passed only because it stopped short of saving.

### Risk Assessment
- Could this hide a real bug? No. The *analysis* being tested (threshold → detect) is covered
  directly at every other layer: `tests/core/test_controller.py` (headless pipeline, golden
  snapshot), `tests/qt/test_phase_d.py::test_qt_controller_load_image_emits_state_changed`
  (the Qt wrapper still exists and is still tested), and
  `tests/qt/test_session_controller.py::test_happy_path_persists_run_with_psd` (the same two
  steps run for real inside the cockpit's worker).
- What might go untested? Only the *menu wiring* to those steps, which no longer exists.

### Linked Code Changes
- `groundscope/qt/main_window.py`: `_build_menus` no longer creates the Analyze menu.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

---

[2026-07-22 17:26] - Test Change: test_analyze_actions_disabled_outside_library_mode (deleted)

### Original Behavior
Asserted `threshold_action`/`detect_action` were enabled in Library mode and disabled in Session
mode (`_update_analyze_actions_enabled`). Failed because all three symbols were removed.

### Change Made
Deleted from `tests/qt/test_phase_d.py`.

### Justification
This test existed solely to gate the Phase-5 bridge to the mode that owned it. With the bridge
gone there is nothing to gate; keeping a mode-gating test for actions that do not exist would be
asserting the absence of a thing twice (`test_phase_5_analyze_bridge_is_retired` already asserts
the actions are absent).

### Risk Assessment
- Could this hide a real bug? No. Mode switching itself — the only other behaviour this test
  touched — remains covered by `tests/qt/test_smoke.py::test_mode_switch_toggles_stacked_index`,
  `test_cmd_1_and_cmd_2_switch_modes` and both launch-rule tests.
- What might go untested? Nothing that still exists.

### Linked Code Changes
- `groundscope/qt/main_window.py`: removed `_update_analyze_actions_enabled` and the
  `stack.currentChanged` connection that drove it.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

---

[2026-07-22 17:26] - Test Change: test_main_window_open_run_loads_image → test_main_window_open_run_shows_the_run_detail_pane

### Original Behavior
Called `window._open_run(run_id)` and asserted the stored run's image landed in
`library_view.image_viewer`, that `controller.state.img_source.size == (26, 18)`, that
`controller.selected_run_id == run_id`, and that `library_view.diameter_card.value_label.text()
== "500 μm"`. Failed because `MainWindow.controller`, `_open_run`, the image viewer and the
metric cards were all removed.

### Change Made
Renamed and rewritten in `tests/qt/test_sidebar.py`. It now emits
`sidebar.run_open_requested` (the same user gesture — double-click / "Open Run") and asserts the
detail stack swapped to the Run pane, that the pane is bound to that run id, and that its D50
reads `"500 µm"`.

### Justification
"Open a stored run and see its numbers" is preserved; only the surface changed, from an image
workspace plus metric cards to the Run detail pane spec §3 describes. The assertion set is
equivalent, not weaker: the D50 check survives verbatim (modulo the micro-sign the new panes use
consistently with the charts and the sidebar), and "which run is on screen" is asserted through
`run_pane.run_id` rather than `controller.selected_run_id`. The dropped image-size assertion
tested that the *source image* was decoded into the analysis workspace; the Run pane deliberately
does not decode the source image (it shows the stored thumbnail and draws its curve from
`psd_json`), so there is nothing equivalent to assert. Image decoding on demand is still covered
where it still happens — `tests/qt/test_library.py::test_open_inspect_opens_the_drawer_on_the_selected_run`
and the two re-analysis tests there.

### Risk Assessment
- Could this hide a real bug? No. The rewritten test drives the same signal the sidebar really
  emits and asserts on rendered content, and `tests/qt/test_library.py` adds 35 tests over the
  same surface (per-node-kind pane swap, metrics, PSD line count, edited badge, sortable tables,
  legacy runs).
- What might go untested? The removed `QtAnalysisController.open_run`/`load_run` path. It still
  has unit coverage via `groundscope.qt.run_lifecycle.load_run`
  (`tests/qt/test_session_controller.py`), and `QtAnalysisController` itself now has no
  production consumer — flagged as a Phase 8 decision.

### Linked Code Changes
- `groundscope/qt/library_view.py`, `groundscope/qt/library/*`: the new detail panes.
- `groundscope/qt/main_window.py`: `_open_run`, `_run_loaded`, `_update_metrics` removed.

### Decision
- ✅ Valid test correction

### Follow-up Required
- Phase 8: decide the fate of `QtAnalysisController`, `HistogramPanel`, `MetricCard`,
  `NewRunDialog` and `StepPanel`/`StepperBar`, all now consumer-less.

---

[2026-07-22 17:26] - Test Change: test_save_report_creates_run_and_assets (deleted; assertions migrated)

### Original Behavior
Loaded an image with `_load_image_path`, hand-populated `controller.state` (including
`state.params.pixel_scale = 10.0`, which no UI path could set), stubbed `NewRunDialog` to
Accepted, called `_save_report`, and asserted the created run's image and thumbnail existed under
`storage.images_dir()` / `storage.thumbnails_dir()` and that `n_particles`, `d50_um`,
`quality_score` and `distribution_tag` were populated. Failed because `_load_image_path` and
`_save_report` were removed.

### Change Made
Deleted from `tests/qt/test_sidebar.py`. Its assertions were **migrated** to a new test on the
successor path: `tests/qt/test_session_controller.py::test_saved_shot_copies_its_image_and_thumbnail_into_app_storage`,
which runs the real cockpit shot pipeline and asserts the same storage-location and
metric-column facts (plus one the original lacked: the stored path is not the caller's path, so
it is demonstrably a copy). Its stale helper `_populate_state_for_save` and the now-unused
`numpy`/`Path`/`QDialog`/`storage` imports went with it.

### Justification
Save Report is removed by design — spec §1 lists the surviving menu bar as "File (New Session,
Import Shot, Export), Help/About", and spec's own Problem section calls out `"Save Report" opens
a dialog titled "New Run"` as a defect. Its function (get a run recorded) is subsumed by the
cockpit, which saves every shot automatically. The test also depended on setting
`state.params.pixel_scale` by hand precisely because the UI it was testing could not do it (see
the `test_analyze_menu_actions...` entry above) — so it was pinning a workflow that no user could
complete. The genuinely valuable assertions were about `save_current_run`'s storage contract, and
those were carried over intact rather than dropped.

### Risk Assessment
- Could this hide a real bug? No — this is the one deletion where losing coverage was a real
  risk, and it was addressed by migration rather than by argument. The migrated test was
  confirmed to exercise `storage.images_dir()`/`thumbnails_dir()` through the same
  `run_lifecycle.save_current_run` call the original did.
- What might go untested? `QtAnalysisController.save_current_run` (the Qt wrapper's own
  error-reporting branches). It has no production consumer left; noted for Phase 8.
- `NewRunDialog` itself is still covered by `test_new_run_dialog_payload`, which was left intact
  (it constructs the dialog directly and does not go through `MainWindow`).

### Linked Code Changes
- `groundscope/qt/main_window.py`: `_save_report` and the File ▸ Save Report action removed;
  `NewRunDialog` no longer imported.
- `groundscope/qt/widgets/sidebar.py`: the burr-set context menu's "New Run" (whose only handler
  was `_save_report`) became "New Session", signal `new_run_requested` → `new_session_requested`.

### Decision
- ✅ Valid test correction

### Follow-up Required
- Phase 8: `NewRunDialog` and `QtAnalysisController.save_current_run` are now consumer-less.

---

[2026-07-22 17:26] - Test Change: test_import_shot_in_session_mode_uses_the_cockpit_flow_not_the_library_loader

### Original Behavior
Monkeypatched `window.controller.load_image` to record calls and asserted it was NOT called
(`loaded == []`) while the grind prompt was armed. Failed because `MainWindow.controller` no
longer exists.

### Change Made
Renamed to `test_import_shot_in_session_mode_uses_the_cockpit_flow` in `tests/qt/test_cockpit.py`
and the `loaded == []` half removed; the grind-prompt assertion is unchanged.

### Justification
The negative assertion existed to prove Import Shot did not fall through to the *other*
recipient. There is no other recipient now — the Library workspace loader is gone — so the
assertion is unfalsifiable rather than merely passing. The positive assertion that carried the
test's meaning ("the cockpit's intake armed") is untouched. Its absent-loader half is now
asserted once, structurally, by
`tests/qt/test_phase_d.py::test_phase_5_analyze_bridge_is_retired`.

### Risk Assessment
- Could this hide a real bug? No. The routing decision now has *more* coverage than before: two
  new tests pin both branches of `_route_image_path`
  (`test_import_shot_in_library_mode_switches_to_the_cockpit`,
  `test_import_shot_with_no_active_session_stays_put_and_says_why`).
- What might go untested? Nothing.

### Linked Code Changes
- `groundscope/qt/main_window.py`: `_route_image_path` no longer branches on the active mode.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

---

[2026-07-22 17:26] - Test Change: test_import_shot_in_library_mode_still_loads_into_the_workspace → test_import_shot_in_library_mode_switches_to_the_cockpit

### Original Behavior
Asserted that File ▸ Import Shot while in Library mode called `window.controller.load_image`
with the chosen path — i.e. it pinned the Library workspace as the recipient. Failed because
`MainWindow.controller` no longer exists.

### Change Made
Rewritten in `tests/qt/test_cockpit.py` to assert the **opposite** behaviour: with a session
running, importing from Library switches the window to Session mode and arms the cockpit's grind
prompt. A companion test was added for the other branch: with no session running, the window
stays in Library and the status bar carries the reason.

### Justification
This is the one inverted expectation in this phase, and it is deliberate. Spec §2 gives the
Session screen sole ownership of image intake ("drag-and-drop anywhere on the session screen,
plus an optional watch folder"), and spec §1 removes the Library-side import affordances
("The sidebar drop card and '+ New Analysis' button"). The old expectation was correct only
while the Phase-5 bridge existed. Answer to the required question: this is fixing the test to
match a requirement that changed, not hiding a bug — the previous recipient was removed on
purpose, and the replacement asserts that images still reach a real destination rather than
being dropped.

### Risk Assessment
- Could this hide a real bug? The specific bug worth worrying about is "an imported image
  silently goes nowhere". Both tests exist precisely to make that impossible to ship: one
  asserts arrival at the prompt, the other asserts an explicit user-visible explanation when
  there is nowhere to send it.
- What might go untested? The Library workspace loader, which is gone.

### Linked Code Changes
- `groundscope/qt/main_window.py`: `_route_image_path` sends every image to
  `SessionView.receive_image`, switching mode first when a session is active.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

---

[2026-07-22 17:30] - Test Change: test_stepper_reflects_state_progress (deleted)

### Original Behavior
- In `tests/qt/test_phase_d.py`, constructed a `StepperBar` (five-pill workflow stepper) and a
  `QtAnalysisController`, and asserted `active_index` advanced as image/scale state progressed.

### Change Made
- Deleted the test function and its now-unused `from groundscope.qt.widgets.stepper import
  StepperBar` import from `tests/qt/test_phase_d.py`.
- File path: `tests/qt/test_phase_d.py`.
- Linked deletion: `groundscope/qt/widgets/stepper.py` (`StepperBar`) removed outright.

### Justification
- Is this fixing the test or hiding a bug? Neither — `StepperBar` is dead code. `grep -rn
  StepperBar groundscope/ tests/` before this change showed only the widget's own definition and
  this test constructing it; no production widget (`main_window.py`, `session_view.py`,
  `library_view.py`, cockpit assembly) imports or instantiates it. The prior phase's own
  work-log entry (Phase 7b-2 completion) already named `StepperBar` as a Phase 8 cleanup
  candidate. This is the direct unit test of a widget being removed by the redesign, so it goes
  with it (CLAUDE.md test-integrity rule: legitimate when the code under test is deleted, not
  when the test is inconvenient).

### Risk Assessment
- Could this hide a real bug? No — nothing in the shipped app can reach `StepperBar` anymore, so
  no behavior it verified is still exercised by real code paths.
- What scenarios now go untested? None that matter: the five-step workflow this stepper reflected
  belonged to the Phase-5 manual Library pipeline, which `test_phase_5_analyze_bridge_is_retired`
  (same file, kept) already pins as retired.

### Linked Code Changes
- `groundscope/qt/widgets/stepper.py` deleted.
- `resources/styles/groundscope.qss`: removed the three `QFrame[stepperPill="true"]` rule blocks
  (only consumer of that dynamic property).

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

---

[2026-07-22 17:35] - Test Change: test_metric_card_renders (deleted)

### Original Behavior
- In `tests/qt/test_smoke.py`, constructed a bare `MetricCard` and asserted it renders visible.

### Change Made
- Deleted the test function and its now-unused `from groundscope.qt.widgets.metric_card import
  MetricCard` import from `tests/qt/test_smoke.py`.
- Linked deletion: `groundscope/qt/widgets/metric_card.py` (`MetricCard`, `DiameterCard`,
  `UniformityCard`, `ParticlesCard`, `QualityCard`) removed outright.

### Justification
- `grep -rn "MetricCard\|DiameterCard\|UniformityCard\|ParticlesCard\|QualityCard" groundscope/
  tests/` before this change showed only `metric_card.py`'s own definitions and test usages
  (`test_smoke.py`, `tests/qt/test_phase_e.py`) — no production widget constructs any of these
  cards. `tests/qt/test_phase_d.py::test_phase_5_analyze_bridge_is_retired` already pins
  `"metric_cards"`/`"diameter_card"` as absent from `window.library_view`. The prior phase's
  work-log named `MetricCard` a Phase 8 cleanup candidate. Direct unit test of a deleted widget.

### Risk Assessment
- Could this hide a real bug? No — no live code path constructs a `MetricCard`.
- What now goes untested? Nothing live; the right-column metric-card layout it exercised was
  part of the retired Phase-5 Library workspace.

### Linked Code Changes
- `groundscope/qt/widgets/metric_card.py` deleted.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

---

[2026-07-22 17:35] - Test Change: tests/qt/test_phase_e.py (file deleted: test_quality_gauge_renders, test_metric_cards_populate_from_metrics, test_histogram_panel_updates_both_tabs)

### Original Behavior
- `test_quality_gauge_renders` rendered a bare `QualityGauge` and asserted its paint/score/tag.
- `test_metric_cards_populate_from_metrics` populated `DiameterCard`/`UniformityCard`/
  `ParticlesCard`/`QualityCard` from computed distribution metrics.
- `test_histogram_panel_updates_both_tabs` built a `HistogramPanel` and asserted both its
  Histogram and Cumulative tabs render the expected axis label.
- All three tests exercised only widgets from `metric_card.py`, `quality_gauge.py`, and
  `histogram_panel.py`.

### Change Made
- Deleted `tests/qt/test_phase_e.py` in full (every test in the file targeted a widget removed in
  this same change; no test in the file covered anything else).
- Linked deletions: `groundscope/qt/widgets/quality_gauge.py` (`QualityGauge` — its only
  consumer, `QualityCard`, is also removed) and `groundscope/qt/widgets/histogram_panel.py`
  (`HistogramPanel`) removed outright.

### Justification
- `grep -rn QualityGauge groundscope/ tests/` showed only `metric_card.py`'s `QualityCard`
  (removed above) and this file's own test — no other widget imports `QualityGauge`.
- `grep -rn HistogramPanel groundscope/ tests/` showed the class definition, this file's test,
  and three *docstring-only* mentions (`library_view.py`, `library/run_pane.py`,
  `session_psd_chart.py`) explaining design history — none of them `import` or construct
  `HistogramPanel`. `library_view.py`'s actual import list (read in full) has no
  `histogram_panel` import. `SessionPsdChart` is `run_pane.py`'s real PSD widget instead (its
  docstring explains why `HistogramPanel` couldn't serve there).
- The prior phase's work-log explicitly flagged `HistogramPanel` and `MetricCard`/`QualityGauge`
  as Phase 8 cleanup candidates ("not deleted — flagged as a Phase 8 decision").

### Risk Assessment
- Could this hide a real bug? No — none of the three widgets has a live production consumer left
  after this change.
- What now goes untested? Nothing live. The historical docstring mentions of `HistogramPanel` in
  `library_view.py`, `run_pane.py`, and `session_psd_chart.py` are left as-is (they narrate why
  the redesign chose `SessionPsdChart` instead, matching this codebase's convention of recording
  phase history in prose — see `inspect_drawer.py`'s note on the already-removed `StepPanel`).

### Linked Code Changes
- `groundscope/qt/widgets/quality_gauge.py` deleted.
- `groundscope/qt/widgets/histogram_panel.py` deleted.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

---

[2026-07-22 17:40] - Test Change: test_qt_controller_load_image_emits_state_changed (deleted)

### Original Behavior
- In `tests/qt/test_phase_d.py`, constructed a `QtAnalysisController`, loaded an image, and
  asserted `state_changed` fired and the controller's `img_source` reflected the loaded image.

### Change Made
- Deleted the test function from `tests/qt/test_phase_d.py`; trimmed its import to
  `from groundscope.qt.controller import first_image_path_from_mime` (dropping
  `QtAnalysisController`, no other test in the file used it).
- Linked deletion: the `QtAnalysisController` class in `groundscope/qt/controller.py` removed;
  the module's two free functions (`polygon_arrays`, `first_image_path_from_mime`) and their
  imports kept, since both are still called by live code
  (`session_controller.py::redetect_in_region` and `main_window.py`/`session_view.py`'s drag-drop
  handlers respectively). The class's two now-unused private helpers (`_image_path_from_input`,
  `_image_path_from_source`) were removed with it — `grep -rn` confirmed no caller outside the
  class.

### Justification
- The brief flagged `QtAnalysisController` as "referenced by 3 files" needing verification.
  Reading each: `main_window.py`'s and `library_view.py`'s mentions are past-tense docstring
  prose ("Through Phase 7b-1 this window also owned a `QtAnalysisController`...", "...a
  `HistogramPanel` driven by `QtAnalysisController` — as a transitional measure") describing
  retired design, not imports; `session_controller.py`'s is a one-line comment ("mirrors
  QtAnalysisController"). `grep -rn "QtAnalysisController("` across `groundscope/` found zero
  constructor calls outside this test file — no production code instantiates it. The prior
  phase's work-log already named it a Phase 8 cleanup candidate, explicitly noting the module's
  `first_image_path_from_mime` helper as the actual live dependency.

### Risk Assessment
- Could this hide a real bug? No — the class has no live caller, so no shipped behavior depended
  on this test.
- What now goes untested? Nothing live. Image loading for the cockpit's own pipeline is covered
  by `tests/qt/test_cockpit.py` and `tests/qt/test_session_controller.py` against
  `SessionController`, the redesign's actual controller.

### Linked Code Changes
- `groundscope/qt/controller.py`: removed `QtAnalysisController` class, `_image_path_from_input`,
  `_image_path_from_source`, and their now-unused imports (`datetime`, `Image`, `QObject`,
  `Signal`, `Session`, `sessionmaker`, `AnalysisController`, `ControllerError`, `AnalysisState`,
  and the `run_lifecycle` names it alone used). Updated the module and `polygon_arrays`
  docstrings, which described `QtAnalysisController` in the present tense, to reflect its
  removal.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

---

[2026-07-22 17:45] - Test Change: test_new_run_dialog_payload (deleted)

### Original Behavior
- In `tests/qt/test_sidebar.py`, constructed a `NewRunDialog`, filled in its fields, and asserted
  `payload()` returned the expected dict.

### Change Made
- Deleted the test function from `tests/qt/test_sidebar.py` (its `NewRunDialog` import was local
  to the function body, so no module-level import needed trimming).
- Linked deletion: `groundscope/qt/dialogs/new_run.py` (`NewRunDialog`, `NewRunValues`) removed
  outright; its re-export dropped from `groundscope/qt/dialogs/__init__.py`.

### Justification
- `grep -rn NewRunDialog groundscope/ tests/` before this change showed only the dialog's own
  definition, its `dialogs/__init__.py` registration, and this test — no production code
  (`sidebar.py`, `main_window.py`, `library_view.py`, `library/*.py`) constructs it. `Sidebar`'s
  own docstring/comment confirms why: the signal that used to open this dialog
  (`new_run_requested`) was replaced by `new_session_requested` when 7b-2 retired the Library
  workspace a run used to be manually created against — "the only way a run gets created" is now
  starting a session. The prior phase's work-log named `NewRunDialog` a Phase 8 cleanup candidate.

### Risk Assessment
- Could this hide a real bug? No — no live code path opens a `NewRunDialog`.
- What now goes untested? Nothing live. Runs are now created by
  `SessionController`/`session_controller.py` from captured shots, covered by
  `tests/qt/test_session_controller.py` and `tests/qt/test_cockpit.py`.

### Linked Code Changes
- `groundscope/qt/dialogs/new_run.py` deleted.
- `groundscope/qt/dialogs/__init__.py`: dropped the `new_run` import and its two `__all__`
  entries.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

---

[2026-07-22 17:50] - Test Change: test_sidebar_emits_run_open_requested (rewritten, not deleted)

### Original Behavior
- Built a flat run list via `Sidebar.set_run_list("All Samples", [run])`, then called
  `sidebar._activate_index(run_index)` on the resulting run node and asserted
  `run_open_requested` fired with the run's id.

### Change Made
- `groundscope/qt/widgets/sidebar.py`: removed the `set_run_list` method.
- `tests/qt/test_sidebar.py`: rewrote the test to build the tree via `set_collections`
  (grinder → burr set → legacy run, i.e. a run with `session_id=None` hanging directly under its
  burr set per the existing "legacy runs" branch) instead of `set_run_list`, then exercises the
  same `_activate_index(run_index)` call and the same assertion. Test name and the behavior it
  pins (double-click a run node → `run_open_requested(run.id)`) are unchanged.

### Justification
- Is this fixing the test or hiding a bug? Neither of the risky kinds. `grep -rn set_run_list
  groundscope/ tests/` showed only the method's own definition and this one test calling it — no
  production pane builds the flat "All Samples"/"Favorites" smart-collection view `set_run_list`
  existed for; `Sidebar`'s own docstring documents that image import and analysis both moved out
  of the sidebar in the redesign, and collections are now strictly Grinder > Burr Set > Session >
  Run (spec §3). So `set_run_list` itself is correctly dead and removed.
- However, `_activate_index`'s `NODE_RUN` branch (the thing this test actually verifies —
  double-clicking a run node emits `run_open_requested`) is *not* dead: it is exercised by every
  real tree `set_collections` builds, i.e. every actual Library sidebar interaction. This test
  was its only coverage (confirmed via
  `grep -rn "_activate_index\|run_open_requested" tests/qt/*.py` — the only other
  `run_open_requested` use, in `test_main_window_open_run_shows_the_run_detail_pane`, emits the
  signal directly rather than through a double-click, so it doesn't cover `_activate_index`).
  Deleting the test outright rather than rewriting it would have silently dropped coverage of
  live, real-tree double-click behavior — the CLAUDE.md test-integrity rule this whole log exists
  to guard against. Rewriting to build the same tree shape via the live `set_collections` API
  preserves the exact behavior under test while dropping only the dead ingredient
  (`set_run_list`).

### Risk Assessment
- Could this hide a real bug? No — the assertion and the code path it drives
  (`_activate_index` → `run_open_requested`) are identical to before; only how the tree is built
  changed, from a retired helper to the live one.
- What now goes untested? Nothing. Coverage of double-click-to-open is preserved rather than
  lost.

### Linked Code Changes
- `groundscope/qt/widgets/sidebar.py`: removed `set_run_list`.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.

[2026-08-10 14:47] - Test Change: test_selecting_a_burr_set_shows_its_sessions_and_no_faked_drift_chart

### Original Behavior
- Asserted the burr-set pane shows the `_DRIFT_NOTICE` placeholder ("not available yet"),
  because the V1 spec withdrew the drift chart.
- Fails now because the drift chart is being implemented (spec
  `docs/superpowers/specs/2026-08-10-burr-wear-drift-chart-design.md`).

### Change Made
- Renamed to `test_selecting_a_burr_set_shows_its_sessions_and_drift_chart`; the
  drift-notice assertion became assertions on the rendered chart (one "6.0" line across
  both seeded sessions, 520 → 410; single-session / excluded / legacy runs dropped).
- File: `tests/qt/test_library.py`

### Justification
- Requirement changed: the withdrawal the old test pinned down is exactly what this
  feature removes. Session-table assertions are preserved unchanged.

### Risk Assessment
- Not masking a bug — behavior replacement, and the new assertions are strictly stronger
  (they pin data, order, and filtering, not just a label string).

### Linked Code Changes
- `groundscope/qt/library/burr_set_pane.py`, `groundscope/qt/library_view.py`,
  `groundscope/qt/widgets/drift_chart.py`.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.
