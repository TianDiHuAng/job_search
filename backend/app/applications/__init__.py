"""Application tracking for the M6 semi-automatic apply + kanban feature.

Task 1 introduces the persistence tables (:class:`app.models.Application` /
:class:`app.models.ApplicationEvent`) and the pure status-transition rules in
:mod:`app.applications.status`. Later tasks add the user-scoped repository, the
semi-automatic prepare service and the HTTP API.

Nothing in this package submits forms, drives a browser, or talks to a
recruitment site: the workflow is "prepare materials, then let the user open the
job page and submit themself".
"""

from app.applications.status import (
    ALLOWED_STATUSES,
    StatusEffects,
    can_transition,
    next_status_effects,
)

__all__ = [
    "ALLOWED_STATUSES",
    "StatusEffects",
    "can_transition",
    "next_status_effects",
]
