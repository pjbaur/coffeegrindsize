# First-Run Guided Chain Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On a database with no burr sets, File → New Session walks the user through New Grinder → New Burr Set → New Session instead of dead-ending on empty combos.

**Architecture:** All changes live in `MainWindow` (`groundscope/qt/main_window.py`). The two existing creation handlers change return type `None` → `bool` so `_new_session` can chain them with clean aborts. The dialog classes are untouched. Preselection between steps rides on the existing `_selected_burr_set_id` mechanism.

**Tech Stack:** PySide6, pytest-qt, SQLAlchemy (in-memory SQLite in tests).

**Spec:** `docs/superpowers/specs/2026-08-12-first-run-guided-chain-design.md`

## Global Constraints

- Run every command from the repository root.
- Test command: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q`. Baseline is **418 passed**; after Task 1 it must be **423 passed** (418 + 5 new). It must not drop.
- Lint: `uv run --extra dev ruff check .` must stay clean (rules `E,F,W,I` — import sorting enforced).
- Do **not** modify existing tests. If one appears to need changing, stop and log it in `.claude/test-change-log.md` per `CLAUDE.md`.
- Every commit message ends with: `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`
- The chain must trigger **only** when no burr set exists anywhere. Any existing burr set → behavior byte-for-byte unchanged.
- `.claude/work-log.md` is append-only.

---

### Task 1: The guided chain and its tests

**Files:**
- Modify: `groundscope/qt/main_window.py` — `_new_session` (~line 234), `_new_grinder` (~line 329), `_new_burr_set` (~line 343)
- Test: `tests/qt/test_first_run_chain.py` (new file)

**Interfaces:**
- Consumes (all existing, unchanged): `NewGrinderDialog(parent)` / `.values() -> NewGrinderValues(name, notes)`; `NewBurrSetDialog(grinders, selected_grinder_id=..., parent=...)` / `.values() -> NewBurrSetValues(grinder_id, name, installed_at, rotation_count, notes)`; `NewSessionDialog(grinders, selected_burr_set_id=..., parent=...)`; `self._list_grinders_with_burr_sets() -> list[Grinder]` (eager-loads `burr_sets`); `self._selected_burr_set_id` (set by `_new_burr_set` on success).
- Produces: `_new_grinder() -> bool`, `_new_burr_set(grinder_id: int | None = None) -> bool` — `True` iff the dialog was accepted **and** the create succeeded. Task 2 relies on nothing from this task beyond its completion.

- [ ] **Step 1: Write the failing tests**

Create `tests/qt/test_first_run_chain.py`:

```python
"""First-run guided chain: New Session on an empty DB walks through grinder and burr-set creation.

Spec: docs/superpowers/specs/2026-08-12-first-run-guided-chain-design.md — the chain runs only
when no burr set exists anywhere; any existing burr set leaves _new_session unchanged.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from typing import Any

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QDialog

from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.qt.dialogs.new_burr_set import NewBurrSetValues
from groundscope.qt.dialogs.new_grinder import NewGrinderValues
from groundscope.qt.dialogs.new_session import NewSessionValues


class _FakeNewGrinderDialog:
    accept = True
    constructed = False

    def __init__(self, parent=None):  # noqa: ANN001
        type(self).constructed = True

    def exec(self):
        return QDialog.DialogCode.Accepted if type(self).accept else QDialog.DialogCode.Rejected

    def values(self):
        return NewGrinderValues(name="Kingrinder K6")


class _FakeNewBurrSetDialog:
    accept = True
    constructed = False
    grinders_seen: list[Any] = []
    selected_grinder_id_seen: Any = "unset"

    def __init__(self, grinders=None, *, selected_grinder_id=None, parent=None):  # noqa: ANN001
        type(self).constructed = True
        type(self).grinders_seen = list(grinders or [])
        type(self).selected_grinder_id_seen = selected_grinder_id

    def exec(self):
        return QDialog.DialogCode.Accepted if type(self).accept else QDialog.DialogCode.Rejected

    def values(self):
        return NewBurrSetValues(grinder_id=type(self).grinders_seen[0].id, name="Stock burrs")


class _FakeNewSessionDialog:
    constructed = False
    selected_burr_set_id_seen: Any = "unset"

    def __init__(self, grinders=None, *, selected_burr_set_id=None, parent=None):  # noqa: ANN001
        type(self).constructed = True
        type(self).grinders_seen = list(grinders or [])
        type(self).selected_burr_set_id_seen = selected_burr_set_id

    def exec(self):
        return QDialog.DialogCode.Accepted

    def values(self):
        burr_set = type(self).grinders_seen[0].burr_sets[0]
        return NewSessionValues(burr_set_id=burr_set.id)


@pytest.fixture()
def window(qtbot, session_factory, data_dir):
    from groundscope.qt.main_window import MainWindow

    widget = MainWindow(session_factory=session_factory)
    qtbot.addWidget(widget)
    widget.resize(1200, 800)
    return widget


@pytest.fixture()
def _fake_dialogs(monkeypatch):
    from groundscope.qt import main_window as module

    for fake in (_FakeNewGrinderDialog, _FakeNewBurrSetDialog, _FakeNewSessionDialog):
        fake.constructed = False
    _FakeNewGrinderDialog.accept = True
    _FakeNewBurrSetDialog.accept = True
    monkeypatch.setattr(module, "NewGrinderDialog", _FakeNewGrinderDialog)
    monkeypatch.setattr(module, "NewBurrSetDialog", _FakeNewBurrSetDialog)
    monkeypatch.setattr(module, "NewSessionDialog", _FakeNewSessionDialog)


def _counts(session_factory):
    """(grinder count, burr-set count) — list_burr_sets is per-grinder, so sum over grinders."""
    with session_scope(session_factory) as session:
        grinders = repository.list_grinders(session)
        burr_sets = sum(len(repository.list_burr_sets(session, grinder.id)) for grinder in grinders)
        return len(grinders), burr_sets


def test_empty_db_runs_the_full_chain_to_a_started_session(window, session_factory, _fake_dialogs):
    from groundscope.qt.widgets.mode_switch import SESSION

    window._new_session()

    assert _counts(session_factory) == (1, 1)
    assert _FakeNewSessionDialog.constructed
    assert window.session_controller.active_session is not None
    assert window.stack.currentIndex() == SESSION


def test_chain_preselects_the_created_grinder_and_burr_set(window, session_factory, _fake_dialogs):
    window._new_session()

    with session_scope(session_factory) as session:
        grinder = repository.list_grinders(session)[0]
        burr_set = repository.list_burr_sets(session)[0]
    assert _FakeNewBurrSetDialog.selected_grinder_id_seen == grinder.id
    assert _FakeNewSessionDialog.selected_burr_set_id_seen == burr_set.id


def test_cancel_at_grinder_step_creates_nothing_and_stops(window, session_factory, _fake_dialogs):
    _FakeNewGrinderDialog.accept = False

    window._new_session()

    assert _counts(session_factory) == (0, 0)
    assert not _FakeNewBurrSetDialog.constructed
    assert not _FakeNewSessionDialog.constructed


def test_cancel_at_burr_set_step_keeps_the_grinder_and_stops(window, session_factory, _fake_dialogs):
    _FakeNewBurrSetDialog.accept = False

    window._new_session()

    assert _counts(session_factory) == (1, 0)
    assert not _FakeNewSessionDialog.constructed


def test_existing_grinder_without_burr_sets_skips_the_grinder_step(window, session_factory, _fake_dialogs):
    with session_scope(session_factory) as session:
        grinder_id = repository.create_grinder(session, "Pre-existing").id

    window._new_session()

    assert not _FakeNewGrinderDialog.constructed
    assert _FakeNewBurrSetDialog.constructed
    assert _FakeNewBurrSetDialog.selected_grinder_id_seen == grinder_id
    assert _FakeNewSessionDialog.constructed
```

Regression coverage for "a burr set exists → no chain" already lives in the existing suite: `tests/qt/test_cockpit.py::test_new_session_menu_starts_a_session_and_switches_to_session_mode` runs `_new_session` against a DB seeded with a burr set while only `NewSessionDialog` is faked — if the chain fired there, the un-faked `NewGrinderDialog`/`NewBurrSetDialog` construction would fail the test. Do not duplicate it.

- [ ] **Step 2: Run the new tests to verify they fail**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_first_run_chain.py -v`
Expected: the two cancel tests may already pass vacuously; the chain tests FAIL (no grinder/burr-set dialog is ever opened by `_new_session` today, so counts stay `(0, 0)` and `session` stays `None`).

(Verified against the codebase: `repository.list_burr_sets(session, grinder_id)` is per-grinder — hence the sum in `_counts`; the mode assertion via `window.stack.currentIndex() == SESSION` and the `window`/`data_dir` fixtures follow `tests/qt/test_cockpit.py`; the active session lives at `session_controller.active_session`.)

- [ ] **Step 3: Change the creation handlers to report success**

In `groundscope/qt/main_window.py`, change `_new_grinder` and `_new_burr_set` to return `bool`. Final state:

```python
    def _new_grinder(self) -> bool:
        """Returns True iff the dialog was accepted and the grinder was created."""
        dialog = NewGrinderDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        values = dialog.values()
        try:
            with session_scope(self.session_factory) as session:
                repository.create_grinder(session, values.name, notes=values.notes)
        except Exception as exc:  # noqa: BLE001
            self._show_error(str(exc))
            return False
        self._refresh_collections()
        self.statusBar().showMessage("Grinder created")
        return True

    def _new_burr_set(self, grinder_id: int | None = None) -> bool:
        """Returns True iff the dialog was accepted and the burr set was created."""
        grinders = self._list_grinders()
        dialog = NewBurrSetDialog(grinders, selected_grinder_id=grinder_id, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        values = dialog.values()
        try:
            with session_scope(self.session_factory) as session:
                burr_set = repository.create_burr_set(
                    session,
                    values.grinder_id,
                    values.name,
                    installed_at=values.installed_at,
                    rotation_count=values.rotation_count,
                    notes=values.notes,
                )
                self._selected_burr_set_id = burr_set.id
        except Exception as exc:  # noqa: BLE001
            self._show_error(str(exc))
            return False
        self._refresh_collections()
        self.statusBar().showMessage("Burr set created")
        return True
```

Only the signatures, the `return` statements, and the docstrings are new; every other line is the existing body. Both methods stay connected to their sidebar signals — Qt discards slot return values, so the callers need no change.

- [ ] **Step 4: Add the chain to `_new_session`**

The method currently builds the dialog with an inline `self._list_grinders_with_burr_sets()` call. Hoist that into a variable and insert the pre-flight above it. Final state of the changed region (the existing method comment and everything from `if dialog.exec()` down are unchanged):

```python
    def _new_session(self) -> None:
        # Takes no arguments on purpose: it is a ``QAction.triggered`` slot, and that signal
        # carries a ``checked`` bool that would land in any parameter offered here — silently, and
        # as a perfectly valid ``int``. Callers that want a particular burr set preselected set
        # ``_selected_burr_set_id`` first (see _new_session_for_burr_set).
        grinders = self._list_grinders_with_burr_sets()
        if not any(grinder.burr_sets for grinder in grinders):
            # First-run dead end: with no burr set anywhere the session dialog is two empty
            # combos and a disabled OK, and grinder creation is otherwise reachable only from
            # the sidebar context menu. Chain the existing creation dialogs instead. Cancel at
            # any step aborts; anything already created stays — it is real data the user asked
            # for, not scaffolding to roll back.
            if not grinders:
                if not self._new_grinder():
                    return
                grinders = self._list_grinders_with_burr_sets()
            sole_grinder_id = grinders[0].id if len(grinders) == 1 else None
            if not self._new_burr_set(sole_grinder_id):
                return
            grinders = self._list_grinders_with_burr_sets()
        dialog = NewSessionDialog(
            grinders, selected_burr_set_id=self._selected_burr_set_id, parent=self
        )
```

- [ ] **Step 5: Run the new tests to verify they pass**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_first_run_chain.py -v`
Expected: PASS, 5 tests.

- [ ] **Step 6: Run the full suite and lint**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q && uv run --extra dev ruff check .`
Expected: `423 passed` and `All checks passed!`. If an existing test fails, fix the implementation — not the test.

- [ ] **Step 7: Commit**

```bash
git add groundscope/qt/main_window.py tests/qt/test_first_run_chain.py
git commit -m "feat: guide first-run users from New Session to their first grinder

On a database with no burr sets, File > New Session dead-ended: two empty
combos and a disabled OK, with grinder creation reachable only through the
sidebar right-click menu. Found during the manual GUI pass of the packaged
app.

_new_session now detects the dead end and chains the existing dialogs -
New Grinder > New Burr Set (grinder preselected) > New Session (burr set
preselected). Cancel at any step aborts; entities already created stay.
Any existing burr set leaves the flow unchanged.

_new_grinder and _new_burr_set now return bool so the chain can abort
cleanly; their signal callers discard return values.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: Close out

**Files:**
- Modify: `BACKLOG.md` (item 6)
- Modify: `.claude/work-log.md` (append)

**Interfaces:**
- Consumes: Task 1 complete and committed.
- Produces: nothing downstream.

- [ ] **Step 1: Mark BACKLOG item 6 shipped**

In `BACKLOG.md`, change the item 6 header to `### 6. First-run empty state: guided chain to the first session — SHIPPED 2026-08-12` and replace the sentence `Fix in progress (spec ...)` with `Done: spec docs/superpowers/specs/2026-08-12-first-run-guided-chain-design.md, plan docs/superpowers/plans/2026-08-12-first-run-guided-chain.md. Original problem text kept below for context.` — keeping the rest of the item text in place, matching the house style of items 1–3.

- [ ] **Step 2: Append the work-log entry**

Append to `.claude/work-log.md` (fill in the real time):

```markdown

[2026-08-12 HH:MM] - First-run guided chain: shipped

### Context
BACKLOG item 6. Executed docs/superpowers/plans/2026-08-12-first-run-guided-chain.md.

### Actions Taken
- _new_grinder/_new_burr_set return bool; _new_session chains New Grinder ->
  New Burr Set -> New Session when no burr set exists anywhere.
- tests/qt/test_first_run_chain.py: 5 tests (full chain, preselection, cancel at each
  step, grinder-without-burr-set entry). Suite 423 passed, ruff clean.

### Decisions
- Chain triggers only when zero burr sets exist; any existing burr set leaves
  _new_session unchanged.
- Cancel keeps already-created entities (real data, not scaffolding).

### Issues / Blockers
- None.

### Status
- ✅ Completed

### Next Steps
- User re-run of the packaged-app GUI pass now reaches a session on a fresh DB.
- Remaining backlog: items 4 (Continuity Camera) and 5 (packaging follow-ups).

### Plan Tracking
- docs/superpowers/plans/2026-08-12-first-run-guided-chain.md — Tasks 1-2 complete.
```

- [ ] **Step 3: Tick this plan's checkboxes**

Mark every step checkbox in `docs/superpowers/plans/2026-08-12-first-run-guided-chain.md` complete (`- [ ]` → `- [x]`), per the CLAUDE.md rule that steps are marked complete in both the plan file and the work log.

- [ ] **Step 4: Commit**

```bash
git add BACKLOG.md .claude/work-log.md docs/superpowers/plans/2026-08-12-first-run-guided-chain.md
git commit -m "docs: close out first-run guided chain (BACKLOG item 6)

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

## Done when

- On an empty database, File → New Session produces a grinder, a burr set, and a started session via three chained dialogs.
- With any burr set present, `_new_session` behaves exactly as before.
- `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q` reports 423 passed; ruff clean.
