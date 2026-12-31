# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from plane.app.permissions import ROLE, allow_permission, is_project_or_workspace_admin, issue_hidden_from_guest
from plane.app.views.base import BaseViewSet
from plane.db.models import Issue
from plane.utils.work_logs import WorkLogSerializer, change_log, queue_work_log_activity, work_log_snapshot


class IssueWorkLogViewSet(BaseViewSet):
    serializer_class = WorkLogSerializer

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def list(self, request, slug, project_id, issue_id):
        if issue_hidden_from_guest(request, slug, project_id, issue_id):
            raise PermissionDenied()
        issue = get_object_or_404(Issue.objects, workspace__slug=slug, project_id=project_id, pk=issue_id)
        return Response(work_log_snapshot(issue))

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def create(self, request, slug, project_id, issue_id):
        return self._write(request, slug, project_id, issue_id)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def partial_update(self, request, slug, project_id, issue_id, pk):
        return self._write(request, slug, project_id, issue_id, pk)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def destroy(self, request, slug, project_id, issue_id, pk):
        return self._write(request, slug, project_id, issue_id, pk, delete=True)

    @transaction.atomic
    def _write(self, request, slug, project_id, issue_id, pk=None, delete=False):
        issue = get_object_or_404(
            Issue.issue_objects.select_for_update(of=("self",)),
            workspace__slug=slug,
            project_id=project_id,
            pk=issue_id,
        )
        if issue.archived_at is not None:
            raise PermissionDenied("Archived work items are read-only.")
        log = None
        if pk:
            log = get_object_or_404(issue.work_logs, pk=pk)
            if log.created_by_id != request.user.id and not is_project_or_workspace_admin(
                request.user.id, project_id, slug
            ):
                raise PermissionDenied("Only the author and admins can change this work log.")
        data = {}
        previous_minutes = log.minutes if log is not None else None
        if not delete:
            serializer = WorkLogSerializer(data=request.data, partial=pk is not None)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
        change_log(issue, request.user.id, data, log=log, delete=delete)
        action = "deleted" if delete else ("updated" if log is not None else "created")
        activity_payload = {
            "work_log": {
                "action": action,
                "id": str(
                    log.pk
                    if log is not None
                    else next(iter(issue.work_logs.order_by("-created_at").values_list("pk", flat=True)))
                ),
                "minutes": None if delete else data.get("minutes", log.minutes if log is not None else None),
                "old_minutes": previous_minutes,
            }
        }
        Issue.objects.filter(pk=issue.pk).update(
            actual_minutes=issue.actual_minutes,
            remaining_minutes=issue.remaining_minutes,
            updated_at=timezone.now(),
            updated_by_id=request.user.id,
        )
        queue_work_log_activity(
            issue_id=issue.pk,
            project_id=project_id,
            actor_id=request.user.id,
            payload=activity_payload,
        )
        return Response(work_log_snapshot(issue), status=status.HTTP_200_OK if pk else status.HTTP_201_CREATED)
