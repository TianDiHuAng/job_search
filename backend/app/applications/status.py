"""Pure status-transition rules for the application kanban workflow.

The board moves ``saved -> preparing -> applied -> interviewing -> offer`` with
``rejected`` and ``archived`` as terminal-ish branches. These helpers are pure
(no database, no I/O) so both the future repository and the API layer can reuse
them and they can be unit-tested without any persistence.

The rules are deliberately simple and documented:

* Any move between known statuses is allowed.
* Moving *into* ``rejected`` or ``archived`` is always allowed.
* Re-opening an ``archived`` application directly into a post-submission state
  (``applied`` or ``offer``) is blocked; it must go back through ``preparing``
  (or an earlier state) first.
* Unknown statuses are treated as invalid here; the API layer maps a rejected
  real request to ``422``.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Every status an :class:`~app.models.Application` row may hold. Must stay in
#: sync with the ``ck_application_status`` database check constraint.
ALLOWED_STATUSES: set[str] = {
    "saved",
    "preparing",
    "applied",
    "interviewing",
    "offer",
    "rejected",
    "archived",
}

#: Statuses that are always reachable from any other status.
_ALWAYS_ALLOWED_TARGETS = frozenset({"rejected", "archived"})

#: Statuses an ``archived`` application may not re-open into directly.
_ARCHIVED_REOPEN_BLOCKED = frozenset({"applied", "offer"})


@dataclass(frozen=True)
class StatusEffects:
    """Side effects a status transition implies for the application row."""

    set_applied_at: bool = False


def can_transition(old: str | None, new: str) -> bool:
    """Return whether moving ``old`` -> ``new`` is an allowed board move.

    ``old`` may be ``None`` for a freshly created application (any known ``new``
    is allowed). Unknown statuses make the transition invalid.
    """
    if new not in ALLOWED_STATUSES:
        return False
    if old is None:
        return True
    if old not in ALLOWED_STATUSES:
        return False
    if new in _ALWAYS_ALLOWED_TARGETS:
        return True
    if old == "archived" and new in _ARCHIVED_REOPEN_BLOCKED:
        return False
    return True


def next_status_effects(old: str | None, new: str) -> StatusEffects:
    """Return the ``applied_at`` side effect of an ``old`` -> ``new`` move.

    Entering ``applied`` from any other status requests stamping ``applied_at``.
    The repository still writes it only when the column is empty, so the first
    entry wins and re-entering ``applied`` never overwrites the original time.
    """
    entering_applied = new == "applied" and old != "applied"
    return StatusEffects(set_applied_at=entering_applied)
