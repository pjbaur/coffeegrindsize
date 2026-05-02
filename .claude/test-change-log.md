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
