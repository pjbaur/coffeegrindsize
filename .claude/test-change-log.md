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
