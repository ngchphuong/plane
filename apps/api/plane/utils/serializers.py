# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Third party imports
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

# Module imports
from plane.app.permissions import ROLE, is_project_or_workspace_admin
from plane.db.models import IssueAssignee, ProjectMember, State, StateGroup

# Set by the server: created_by and updated_by in BaseModel.save(), deleted_at on delete
AUDIT_FIELDS = ("created_by", "updated_by", "deleted_at")


def validate_issue_work_time(issue, data, context):
    """Each guarded state change requires a new log, regardless of earlier logs."""
    if issue is not None and "state" in data and data["state"] is None:
        data["state"] = State.objects.default_for_project(issue.project_id)
    target = data.get("state")
    changing = issue is not None and target and target.pk != issue.state_id
    logging_work = "work_log" in data
    if changing and target.require_actual_time_on_entry and not logging_work:
        raise serializers.ValidationError({"work_log": "WORK_LOG_REQUIRED"})
    if logging_work and not changing:
        raise serializers.ValidationError({"work_log": "Use the work log endpoint outside a state change."})

    estimating = "estimated_minutes" in data and data["estimated_minutes"] != getattr(issue, "estimated_minutes", None)
    if not logging_work and not estimating:
        return
    actor_id = context.get("actor_id")
    if not actor_id:
        raise PermissionDenied("Work item time requires an authenticated user.")
    project_id = context["project_id"]
    if is_project_or_workspace_admin(actor_id, project_id, context["slug"]):
        return
    if not ProjectMember.objects.filter(
        project_id=project_id, member_id=actor_id, is_active=True, role__gte=ROLE.MEMBER.value
    ).exists():
        raise PermissionDenied("Only members and admins can log work.")
    if not estimating:
        return

    # A reassignment in the same PATCH cannot grant write access to the time fields.
    if issue is not None:
        assigned = IssueAssignee.objects.filter(issue=issue, assignee_id=actor_id).exists()
    else:
        assignees = data.get("assignee_ids") or data.get("assignees") or [context.get("default_assignee_id")]
        assigned = actor_id in assignees
    if not assigned:
        raise PermissionDenied("Only assignees and admins can edit the original estimate.")


def validate_auto_close_state(project, data):
    """While auto-close is on, a project's ``default_state`` must be a cancelled state or null.

    ``project`` is None on create. A stored state is only checked when auto-close is being turned on,
    so that other updates, like changing the months, still work.
    """
    was_on = bool(project and project.close_in)
    if not data.get("close_in", was_on):
        return
    stored = project.default_state if project and not was_on else None
    state = data.get("default_state", stored)
    if state is not None and state.group != StateGroup.CANCELLED.value:
        raise serializers.ValidationError(
            {"default_state": ["Default state should be a cancelled state while auto-close is on"]}
        )


class ReadOnlyAuditFieldsMixin:
    """Make the audit fields read-only on a ``ModelSerializer``.

    This is not in ``Meta.read_only_fields`` because the ``Meta`` of a subclass replaces its parent's.
    """

    def get_extra_kwargs(self):
        extra_kwargs = super().get_extra_kwargs()
        for field_name in AUDIT_FIELDS:
            extra_kwargs[field_name] = {**extra_kwargs.get(field_name, {}), "read_only": True}
        return extra_kwargs


def writable_data(serializer, data):
    """Return ``data`` without the keys that are read-only fields on the bound ``serializer``.

    Read-only fields are ignored on save, so callers use this to keep them out of
    activity and webhook payloads too.
    """
    return {
        key: value
        for key, value in data.items()
        if key != "work_log" and not getattr(serializer.fields.get(key), "read_only", False)
    }
