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
