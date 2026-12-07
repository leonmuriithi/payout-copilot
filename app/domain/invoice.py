"""Invoice lifecycle and role rules."""
from enum import Enum


class Status(str, Enum):
    SUBMITTED = "SUBMITTED"
    FLAGGED = "FLAGGED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PAID = "PAID"


ALLOWED_TRANSITIONS = {
    Status.SUBMITTED: {Status.APPROVED, Status.REJECTED},
    Status.FLAGGED: {Status.APPROVED, Status.REJECTED},
    Status.APPROVED: {Status.PAID, Status.REJECTED},
    Status.REJECTED: set(),
    Status.PAID: set(),
}

ROLE_RANK = {"viewer": 0, "finance": 1, "admin": 2}


class InvalidTransition(Exception):
    pass


class PermissionDenied(Exception):
    pass


def has_role(role, minimum):
    return ROLE_RANK.get(role, -1) >= ROLE_RANK[minimum]


def authorise_transition(current, target, role):
    """Validate a status change and that the actor's role may perform it.

    - Only legal transitions are allowed.
    - Finance can decide ordinary invoices; approving a FLAGGED invoice needs an admin.
    """
    current, target = Status(current), Status(target)
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransition(f"cannot move invoice from {current.value} to {target.value}")
    required = "admin" if (current is Status.FLAGGED and target is Status.APPROVED) else "finance"
    if not has_role(role, required):
        raise PermissionDenied(f"{required} role required for {current.value} -> {target.value}")
