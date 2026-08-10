"""Library-mode detail panes (spec §3).

One small widget per node kind, each with a single ``set_*`` entry point and no database
access of its own — ``LibraryView`` queries and hands them plain data. That split is what lets
these panes be tested against hand-built namespaces and keeps every read in one place.
"""

from groundscope.qt.library.burr_set_pane import BurrSetDetailPane
from groundscope.qt.library.compare_pane import CompareEntry, ComparePane
from groundscope.qt.library.placeholder_pane import PlaceholderPane
from groundscope.qt.library.run_pane import RunDetailPane
from groundscope.qt.library.run_table_pane import RUN_ID_ROLE, SORT_ROLE, RunTablePane
from groundscope.qt.library.session_pane import SessionDetailPane

__all__ = [
    "RUN_ID_ROLE",
    "SORT_ROLE",
    "BurrSetDetailPane",
    "CompareEntry",
    "ComparePane",
    "PlaceholderPane",
    "RunDetailPane",
    "RunTablePane",
    "SessionDetailPane",
]
