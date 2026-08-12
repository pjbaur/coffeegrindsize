# First-Run Guided Chain — Design

**Date:** 2026-08-12
**Backlog item:** 6 (first-run empty state)
**Status:** Approved — ready for implementation planning

## Problem

On a fresh database, File → New Session opens a dialog with two empty combos and a
disabled OK. The only path to creating a grinder is a right-click context menu on the
"All Samples" / "Favorites" nodes in the Library sidebar (`sidebar.py:281`) — nothing in
the UI points at it. A first-run user dead-ends. Found during the 2026-08-12 manual GUI
pass of the packaged app.

## Decision

Guided chain inside `MainWindow._new_session`, chosen over File-menu additions (does not
fix the dead-end dialog itself) and inline creation in the combos (adds nested-dialog or
DB coupling to a currently pure, easily-tested `NewSessionDialog`).

## Behavior

**Trigger rule:** the chain runs only when the New Session dialog would be a dead end —
no burr set exists anywhere. If any burr set exists, behavior is byte-for-byte unchanged.

Flow, all in `_new_session`, before the existing dialog code:

1. **No grinders** → run the existing `_new_grinder` flow (dialog → create → refresh →
   status message). Cancel → abort the chain; nothing created, no session dialog shown.
2. **Still no burr sets** — covers both "grinder just created in step 1" and "grinders
   existed but none has a burr set" → run the existing `_new_burr_set` flow, preselecting
   the sole grinder when exactly one exists (multiple grinders: the burr-set dialog's own
   grinder combo, no preselection). Cancel → abort the chain. A grinder created in
   step 1 **stays** — it is real data the user asked for, not scaffolding to roll back.
3. **Proceed to `NewSessionDialog`** exactly as today. Burr-set preselection is free:
   `_new_burr_set` already stores `_selected_burr_set_id` on success.

## Code changes

- `groundscope/qt/main_window.py` only.
- `_new_grinder` and `_new_burr_set` return type changes `None` → `bool`
  ("dialog accepted and entity created"). Existing callers are Qt signal connections,
  which discard return values — no ripple.
- `_new_session` gains the pre-flight described above. Requires a "does any burr set
  exist" check — derived from the already-loaded `_list_grinders_with_burr_sets()`
  result, not a new query.
- Dialog classes untouched. `NewSessionDialog` stays pure (list in, values out).

## Error handling

Unchanged. Each step already catches its own exceptions, shows `_show_error`, and
refreshes. A failed create counts as "not created": the chain aborts rather than
proceeding to a dialog that would still be a dead end.

## Testing

Qt integration tests on `MainWindow` with the in-memory DB fixture, monkeypatching the
dialogs' `exec` (and `values()`) — the established pattern in the existing Qt tests:

- Empty DB: full chain runs; grinder, burr set, and session all exist afterwards;
  mode switches to Session.
- Cancel at the grinder step: no grinder, no burr set, no session dialog shown.
- Cancel at the burr-set step: grinder kept, no burr set, no session dialog shown.
- Grinder exists, no burr sets: chain starts at step 2 (no grinder dialog).
- A burr set exists: no chain dialogs; `NewSessionDialog` opens directly (regression).

## Out of scope

File-menu New Grinder / New Burr Set actions, sidebar empty-state hints, inline creation
in the session dialog's combos.
