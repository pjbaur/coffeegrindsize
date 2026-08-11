# Cross-Session Compare Overlay — Design

Date: 2026-08-10
Status: Approved
Backlog: `BACKLOG.md` item 2. Spec §3 of the UI redesign
(`2026-07-20-groundscope-ui-redesign-design.md`) left room for it; nothing was built in V1.

## Purpose

Cmd+click (Ctrl on non-mac) two to four sessions in the Library tree and see their PSD curves
and D50 trends overlaid in one detail pane, color-coded per session. Answers "how does this
dial-in compare to that one?" — across any grinders and burr sets, not just siblings.

## Scope decisions (settled with user)

- **Which sessions:** any two sessions anywhere in the tree — cross-burr-set and
  cross-grinder comparisons allowed.
- **How many:** 2–4 sessions per compare. A fifth selection is refused (see Sidebar).
- **PSD curves:** every included run of every compared session is drawn, thin and
  translucent, in its session's color — intra-session spread stays visible.
- **Trend x-axis:** the `TrendChart` all-or-nothing rule, applied globally across ALL
  included runs of ALL compared sessions: every `grind_setting` parses as float → x is the
  numeric setting ("Grind Setting"); otherwise ALL sessions fall back to per-session shot
  order, each 1-indexed oldest → newest by `captured_at` (ties by `id`), axis "Shot (order)".
  Scales are never mixed.
- **No target bands:** targets are per-session; 2–4 overlapping `theme.WARNING` bands would
  clutter and one hue cannot say whose band is whose (same call the drift chart made).
  Targets appear as text in the summary table instead.
- **No span ribbons on the compare trend chart:** up to 4 overlapping ribbons are
  unreadable; spread is already visible in the PSD overlay.

## Series colors

New theme constant:

```python
SERIES = ("#2A78D6", "#EB6834", "#1BAF7A", "#EDA100")
```

Validated with the dataviz palette validator on the white card surface (`--surface #FFFFFF
--mode light`): lightness band, chroma floor, CVD separation (worst adjacent ΔE 9.1), and
normal-vision floor (worst adjacent ΔE 22.9) all pass. Aqua and yellow sit below 3:1
contrast on white, which obligates a relief channel: the compare pane's legend + summary
table is that channel (identity is never color-alone). Fixed slot order, never cycled.

**Color follows the session, not its rank:** `LibraryView` keeps a `session_id → color`
assignment; a newly compared session takes the lowest free slot, a deselected session frees
its slot, and surviving sessions never repaint when the selection changes.

## Sidebar multi-select

`groundscope/qt/widgets/sidebar.py`:

- Selection mode `SingleSelection` → `ExtendedSelection`. A plain click still collapses to a
  single selection, so today's behavior is unchanged for it.
- New signals: `compare_requested = Signal(list)` (session ids, click order) and
  `compare_limit_hit = Signal()`.
- Selection logic centralizes on `selectionModel().selectionChanged`:
  - Count selected session-kind nodes (non-session nodes in the selection are ignored for
    compare purposes).
  - ≥ 2 sessions → emit `compare_requested` with their ids in click order. The sidebar
    tracks click order itself from the added/deselected deltas `selectionChanged` provides.
  - < 2 sessions → the existing per-kind single-node emission for the current node.
  - Exactly one signal path fires per selection change; renders stay idempotent.
- `_current_changed` is suppressed while ≥ 2 session nodes are selected — compare owns the
  detail pane, and a current-index move must not thrash it with a single-node render.
- Cap: when a selection change would put more than 4 sessions in the compare, the newcomers
  beyond the fourth (in click order) are programmatically deselected (signals blocked to
  avoid recursion) and `compare_limit_hit` fires once; `LibraryView` surfaces "Compare holds
  up to 4 sessions." as a status message. Shift+click range selection flows through the same
  handler and the same cap — a range can add several sessions at once.

## New widget module: `groundscope/qt/widgets/compare_charts.py`

Shared input shape (defined here):

```python
@dataclass(frozen=True)
class CompareGroup:
    session_id: int
    label: str      # "YYYY-MM-DD · bean" (date always; bean when present)
    color: str      # hex, assigned by LibraryView from theme.SERIES
    runs: list      # duck-typed run objects, excluded ones included
```

Both widgets follow the `TrendChart`/`DriftChart` pattern: `QFrame` objectName `"Card"`,
`FigureCanvasQTAgg`, `Figure(figsize=(5.0, 3.2), dpi=120, facecolor=theme.BG_CARD)`,
centered axes-off empty message. Duck-typed runs; never imports `SavedRun`, `LoadedRun`, or
`data.models.*`. Run inclusion mirrors the single-session widgets: excluded runs dropped by
the charts themselves.

- `ComparePsdChart.set_groups(groups)`: for each group, every included run with a valid
  `psd_json` ({"edges_um": N+1, "mass_frac": N}, same validity rule as `SessionPsdChart`)
  is drawn over bin centers in the group color, linewidth 1.2, alpha 0.55. Log x, axis
  labels as `SessionPsdChart`. One legend entry per group (label, full-opacity color).
  Empty state: "No distribution data in the selected sessions."
- `CompareTrendChart.set_groups(groups)`: runs included when not excluded and `d50_um`
  finite. X per the global all-or-nothing rule above; per group a sorted D50 line with
  markers in the group color; one legend entry per group. Empty state: "No shots to
  compare."
- Aggregation lives in pure module-level helpers (testable without Qt): the global x
  resolution returning per-group point lists plus the axis label, and the psd-curve
  extraction (reused shape from `session_psd_chart._psd_curve`, kept self-contained here
  like `drift_chart` keeps its own helpers).

## New pane: `groundscope/qt/library/compare_pane.py`

`ComparePane(QWidget)` — DB-free, renders what it is handed, no signals in V1.

- API: `set_sessions(entries)` where each entry is a plain object carrying the
  `CompareGroup` fields plus `grinder_name`, `burr_set_name`, `shots` (len of runs),
  `median_d50_um` (median of included finite d50s, else None), `target` text (via
  `_common.format_target`, else "—"). Entries are built by `LibraryView` (the only place
  with DB access); the pane converts them to `CompareGroup`s for its two chart widgets.
- Layout, top to bottom:
  - Heading "Comparing N sessions".
  - Summary table, one row per session: color swatch (16px square in the session color),
    session label, "grinder › burr set" path (any-two-sessions scope means identity needs
    context), shots, median D50, target. This table is the contrast-relief channel.
  - `QSplitter` of `ComparePsdChart` | `CompareTrendChart`, stretch 1:1 (mirrors
    `SessionDetailPane`).
- `set_sessions([])` clears both charts and the table (defensive; `LibraryView` never routes
  < 2 here).

## LibraryView wiring

`groundscope/qt/library_view.py`:

- `_selection` gains a compare variant: `("compare", tuple(session_ids))`. `refresh()` and
  `_render_selection` handle it like every other kind, so post-edit/post-delete re-renders
  work unchanged.
- `show_compare(session_ids)` ← `sidebar.compare_requested`; `compare_limit_hit` → status
  message.
- `_render_compare(ids)`: one `session_scope`; per id: `repository.get_session` (missing
  row → session silently dropped from the compare), `repository.session_runs(db, id,
  include_excluded=True)` snapshotted via `loaded_run_from_model`, plus
  `repository.get_burr_set` / `repository.get_grinder` for the path column. Fewer than 2
  survivors → placeholder pane.
- Color slot assignment (see Series colors) lives here, next to the selection state.
- `ComparePane` added to the detail stack alongside the existing panes.

## Edge cases

- Runs without `psd_json` appear in the trend chart and summary counts but not the PSD
  overlay (existing per-widget tolerance).
- A compared session with zero included runs keeps its table row (0 shots, — median) and
  legend entry; it just draws no curves.
- Legacy NULL-`session_id` runs can never enter a compare — they are not under a session
  node and no session's run query returns them.
- Sessions from the same burr set compare fine; nothing assumes distinct parents.
- Deleting a compared session mid-compare: the next render drops it; below 2 survivors the
  pane gives way to the placeholder.

## Testing

- Unit tests (no Qt): global x-rule (all-numeric, mixed → shot order, per-session
  1-indexing, `captured_at`/`id` tie-break), psd-curve validity, median-d50 helper, color
  slot assignment (stability across add/remove, lowest-free-slot).
- Offscreen widget tests: both charts populated (line/curve counts, legend entries, axis
  labels) and empty; `ComparePane` with namespace fixtures (table rows, swatch colors).
- Sidebar tests: Cmd+click two sessions → `compare_requested` with ids in click order;
  third/fourth session extends; fifth refused + `compare_limit_hit`; mixed-kind selection
  ignores non-session nodes; collapsing to a plain click restores single-node signals.
- LibraryView integration: `show_compare` renders the pane from a seeded DB; deleted
  session drops out; < 2 survivors → placeholder.
- Existing tests expected untouched (the sidebar's single-click path is preserved). Any
  edit that does prove necessary gets logged in `.claude/test-change-log.md`.
- Core analysis modules (`groundscope/analysis`, `groundscope/core`) untouched; baseline
  374 tests stay green.

## Out of scope

- Comparing runs, burr sets, or grinders (session nodes only).
- Persisting a compare (it lives and dies with the tree selection).
- Per-session target bands or span ribbons on the compare charts (decisions above).
- Migrating `DriftChart` off matplotlib's default color cycle onto `theme.SERIES`
  (worthwhile hygiene, separate change).
- Continuity Camera / packaging items (backlog 3–4).
