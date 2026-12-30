# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db.models import Q
from django.utils import timezone

from plane.db.models import AnnualLeaveManagerAssignment, AnnualLeaveRequest, Notification, WorkspaceMember
from plane.utils.permissions.base import ROLE


def notify_leave(request, actor, previous_status):
    """Write in-app notices with the request transaction. Reasons stay on the permission-checked detail."""
    employee = request.employee
    pending = AnnualLeaveRequest.Status.PENDING
    if previous_status == pending:
        # Withdraw obsolete approval links on edit, cancellation or decision.
        Notification.objects.filter(
            entity_name="annual_leave", entity_identifier=request.id, sender="leave_approval"
        ).update(deleted_at=timezone.now())

    recipients = []
    if request.status == pending:
        leads = AnnualLeaveManagerAssignment.objects.filter(employee=employee).values("manager_id")
        reviewers = (
            WorkspaceMember.objects.filter(
                workspace_id=employee.workspace_id,
                is_active=True,
                member__is_active=True,
                member__is_bot=False,
            )
            .filter(Q(role=ROLE.ADMIN.value) | Q(role=ROLE.MEMBER.value, pk__in=leads))
            .exclude(member_id=employee.member_id)
            .values_list("member_id", flat=True)
        )
        recipients.extend((user, "approvals") for user in reviewers)
    if employee.member_id != actor.id:
        recipients.append((employee.member_id, "history"))
    if not recipients:
        return
    year = request.days.order_by("local_date").values_list("local_date", flat=True).first().year
    Notification.objects.bulk_create(
        [
            Notification(
                workspace_id=employee.workspace_id,
                entity_name="annual_leave",
                entity_identifier=request.id,
                triggered_by=actor,
                receiver_id=user_id,
                sender="leave_approval" if tab == "approvals" else "leave_decision",
                data={"year": year, "tab": tab},
                title=(
                    "A leave request needs your review."
                    if tab == "approvals"
                    else f"Your leave request is now {request.status}."
                ),
            )
            for user_id, tab in recipients
        ],
        batch_size=100,
    )
