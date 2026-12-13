"""Roles and permissions (three lines of defence: analysts do, approvers approve, viewers read)."""

from __future__ import annotations

ROLES = ("analyst", "approver", "viewer")

PERMISSIONS: dict[str, frozenset[str]] = {
    "viewer": frozenset({"read"}),
    "analyst": frozenset(
        {
            "read",
            "run",
            "stress",
            "propose_overlay",
            "renew_overlay",
            "request_parameter_change",
            "export",
        }
    ),
    "approver": frozenset(
        {"read", "approve_overlay", "reject_overlay", "approve_parameter_change", "export"}
    ),
}


class PermissionDenied(PermissionError):
    pass


def can(role: str, action: str) -> bool:
    return action in PERMISSIONS.get(role, frozenset())


def require(user: str, role: str | None, action: str) -> None:
    if role is None:
        raise PermissionDenied(f"unknown or inactive user '{user}'")
    if not can(role, action):
        raise PermissionDenied(f"{user} ({role}) may not {action.replace('_', ' ')}")
