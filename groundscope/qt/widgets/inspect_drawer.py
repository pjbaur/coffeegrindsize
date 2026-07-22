"""Session Cockpit inspect drawer (spec §2): per-run review, region/erase tools, overrides.

An overlay panel: 6c positions it over the chart row at ~80% height and owns show/hide timing
via ``open_for``/``close``; this module only builds the widget, no window management.

**Home for two Phase-5-orphaned viewer modes.** ``StepPanel`` (removed in Phase 5) held the only
buttons that ever put the shared ``ImageViewer`` into ``SELECT_REGION`` or ``ERASE`` — see
``shot_rail.py``'s module docstring for the ``SELECT_REFERENCE`` half of this story (owned by
``CalibrationSheet``). This drawer's region/erase buttons are their new (and now only) home.

The drawer never runs analysis itself: ``region_selected``/``erase_requested`` forward the
viewer's own signals outward untouched, and "Re-analyze" only emits ``reanalyze_requested`` for
6c/``SessionController`` to act on. ``open_for`` does not populate a detection overlay from the
run alone — persisted runs carry summary metrics and ``psd_json``, not raw cluster geometry (see
the phase-6b task brief's duck-typed run field list) — so overlay drawing after a reanalysis is
6c's job via ``drawer.viewer.set_cluster_overlays(...)``.
"""

from __future__ import annotations

from typing import Any

from PIL import Image
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from groundscope.core.state import AnalysisParams
from groundscope.qt.widgets.analysis_params_form import AnalysisParamsForm, params_from_json
from groundscope.qt.widgets.image_viewer import ImageViewer, ViewerMode


class InspectDrawer(QWidget):
    reanalyze_requested = Signal(int, object)  # run id, params dict or None ("session params apply")
    exclude_toggled = Signal(int, bool)
    grind_setting_edited = Signal(int, object)  # run id, str or None
    region_selected = Signal(object)
    erase_requested = Signal(float, float, float)
    closed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")

        self._run_id: int | None = None
        self._baseline_params: AnalysisParams = AnalysisParams()
        # The run's own params_json, verbatim, when that's what seeded _baseline_params -- None
        # when the baseline came from session_params instead. This is what lets an untouched
        # Re-analyze tell "this run already has its own override" apart from "this run tracks
        # session params": both look identical as an AnalysisParams baseline, but only the first
        # one must re-emit a dict (its own) rather than None. See _on_reanalyze_clicked.
        self._baseline_override: dict | None = None

        layout = QVBoxLayout(self)

        header = QHBoxLayout()
        header.addWidget(QLabel("Grind setting"))
        self.grind_setting_edit = QLineEdit()
        self.grind_setting_edit.setPlaceholderText("?")
        self.grind_setting_edit.editingFinished.connect(self._on_grind_setting_edited)
        header.addWidget(self.grind_setting_edit)
        header.addStretch(1)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.close)
        header.addWidget(self.close_button)
        layout.addLayout(header)

        self.viewer = ImageViewer()
        self.viewer.region_polygon_selected.connect(self.region_selected)
        self.viewer.erase_requested.connect(self.erase_requested)
        layout.addWidget(self.viewer, 1)

        tools = QHBoxLayout()
        self.region_button = QPushButton("Region")
        self.region_button.setCheckable(True)
        self.region_button.clicked.connect(self._on_region_clicked)
        tools.addWidget(self.region_button)

        self.erase_button = QPushButton("Erase")
        self.erase_button.setCheckable(True)
        self.erase_button.clicked.connect(self._on_erase_clicked)
        tools.addWidget(self.erase_button)

        self.tools_hint_label = QLabel()
        self.tools_hint_label.setObjectName("MetricTag")
        self.tools_hint_label.setVisible(False)
        tools.addWidget(self.tools_hint_label)
        tools.addStretch(1)
        layout.addLayout(tools)

        self.params_form = AnalysisParamsForm()
        layout.addWidget(self.params_form)

        actions = QHBoxLayout()
        self.reanalyze_button = QPushButton("Re-analyze")
        self.reanalyze_button.setProperty("primary", True)
        self.reanalyze_button.clicked.connect(self._on_reanalyze_clicked)
        actions.addWidget(self.reanalyze_button)

        self.exclude_button = QPushButton("Exclude from session")
        self.exclude_button.setCheckable(True)
        self.exclude_button.toggled.connect(self._on_exclude_toggled)
        actions.addWidget(self.exclude_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.hide()

    def open_for(self, run: Any, *, session_params: dict | None = None, image: Image.Image | None = None) -> None:
        """Populate the drawer for ``run``. Toggling the tool buttons resets to IDLE.

        Baseline for the params form — and for deciding whether "Re-analyze" should send ``None``
        (session params apply) or a concrete override dict — is the run's own ``params_json`` if
        it has one, else ``session_params``. NULL/absent ``params_json`` is what "session params
        apply" means (spec §4), so a run with no override starts the form at the session baseline
        and stays at ``None`` until the user actually changes something. A run that *already has*
        an override starts the form there too, but staying untouched must re-emit that same
        override on Re-analyze, not ``None`` — see ``_on_reanalyze_clicked``.

        ``image=None`` *clears* the viewer rather than leaving whatever was there. Skipping the
        call in that case left the previous run's pixmap on screen, which made ``viewer.has_image``
        answer for the wrong run — and the cockpit reads exactly that to decide whether the
        region/erase tools have an image to operate on. A run whose file has gone missing must
        show an empty viewer, not the last readable run's.
        """
        self._run_id = int(getattr(run, "id"))

        run_params_json = getattr(run, "params_json", None)
        if run_params_json:
            self._baseline_override = dict(run_params_json)
            self._baseline_params = params_from_json(run_params_json)
        else:
            self._baseline_override = None
            self._baseline_params = params_from_json(session_params)
        self.params_form.set_values(self._baseline_params)

        self.grind_setting_edit.blockSignals(True)
        self.grind_setting_edit.setText(getattr(run, "grind_setting", None) or "")
        self.grind_setting_edit.blockSignals(False)

        self.exclude_button.blockSignals(True)
        self.exclude_button.setChecked(bool(getattr(run, "excluded", False)))
        self.exclude_button.blockSignals(False)

        self.viewer.set_image(image)  # unconditional: see the docstring's note on has_image
        self._set_tool_mode(ViewerMode.IDLE)
        self.show()

    @property
    def current_run_id(self) -> int | None:
        """The run this drawer is currently open for, or ``None`` when closed.

        Read by the cockpit so the tool signals below (``region_selected`` / ``erase_requested``,
        which carry only geometry) can be attributed to a run without the caller keeping its own
        shadow copy of this state and risking drift.
        """
        return self._run_id

    def set_detection_tools_enabled(self, enabled: bool, *, hint: str = "") -> None:
        """Enable or disable the region/erase tools, with an optional explanatory ``hint``.

        Detection geometry is not persisted with a run (see the module docstring), so whether
        these tools have anything to operate on depends on data the *caller* holds, not on the
        run: the cockpit keeps a small cache of ``AnalysisState``s for shots analyzed this
        session and enables the tools only when this run's is still in it. Disabling drops the
        viewer back to ``IDLE`` first, so a tool left active on the previous run cannot linger
        as a live mode with its button greyed out — the "looks armed but does nothing" state
        this method exists to prevent.
        """
        if not enabled:
            self._set_tool_mode(ViewerMode.IDLE)
        self.region_button.setEnabled(enabled)
        self.erase_button.setEnabled(enabled)
        self.tools_hint_label.setText(hint)
        self.tools_hint_label.setVisible(bool(hint))

    def closeEvent(self, event) -> None:  # noqa: ANN001 - Qt override signature
        self._run_id = None
        self.closed.emit()
        super().closeEvent(event)

    def _set_tool_mode(self, mode: ViewerMode) -> None:
        self.viewer.set_mode(mode)
        self.region_button.setChecked(mode == ViewerMode.SELECT_REGION)
        self.erase_button.setChecked(mode == ViewerMode.ERASE)

    def _on_region_clicked(self, checked: bool) -> None:
        # Region/erase aren't a QButtonGroup (each independently toggles itself off on a second
        # click); _set_tool_mode is what keeps them mutually exclusive, by re-syncing both buttons'
        # checked state to match whichever mode wins.
        self._set_tool_mode(ViewerMode.SELECT_REGION if checked else ViewerMode.IDLE)

    def _on_erase_clicked(self, checked: bool) -> None:
        self._set_tool_mode(ViewerMode.ERASE if checked else ViewerMode.IDLE)

    def _on_grind_setting_edited(self) -> None:
        if self._run_id is None:
            return
        text = self.grind_setting_edit.text().strip()
        self.grind_setting_edited.emit(self._run_id, text or None)

    def _on_exclude_toggled(self, checked: bool) -> None:
        if self._run_id is None:
            return
        self.exclude_toggled.emit(self._run_id, checked)

    def _on_reanalyze_clicked(self) -> None:
        if self._run_id is None:
            return
        if self.params_form.is_at_baseline(self._baseline_params):
            # Untouched: preserve whatever was already pinned to this run, if anything. A run
            # that already had its own params_json must not have it silently cleared to None by
            # an unedited Re-analyze click -- only a run with no prior override collapses to None.
            params = dict(self._baseline_override) if self._baseline_override is not None else None
        else:
            params = self.params_form.values()
        self.reanalyze_requested.emit(self._run_id, params)


__all__ = ["InspectDrawer"]
