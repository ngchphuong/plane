# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.
# ruff: noqa: E501

from datetime import datetime
from zoneinfo import ZoneInfo

from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from plane.app.serializers import (
    AnnualLeaveBalanceSerializer,
    AnnualLeaveLedgerEntrySerializer,
    AnnualLeaveManagerAssignmentSerializer,
    AnnualLeavePeriodSerializer,
    AnnualLeaveRequestSerializer,
)
from plane.app.services.annual_leave import AnnualLeaveService
from plane.app.views.base import BaseAPIView
from plane.db.models import (
    AnnualLeaveBalance,
    AnnualLeaveLedgerEntry,
    AnnualLeaveManagerAssignment,
    AnnualLeavePeriod,
    AnnualLeaveRequest,
    Workspace,
    WorkspaceMember,
)


def workspace(slug):
    return get_object_or_404(Workspace, slug=slug)


def year_param(request, current_workspace):
    value = request.query_params.get("year")
    try:
        return int(value) if value else datetime.now(ZoneInfo(current_workspace.timezone)).year
    except (TypeError, ValueError) as exc:
        raise ValidationError({"year": "Year must be an integer."}) from exc


def balance_data(balance):
    total = AnnualLeaveLedgerEntry.objects.filter(balance=balance).aggregate(total=Sum("minutes_delta"))["total"] or 0
    granted = (
        AnnualLeaveLedgerEntry.objects.filter(balance=balance, entry_type__in=["grant", "adjustment"]).aggregate(
            total=Sum("minutes_delta")
        )["total"]
        or 0
    )
    return {
        **AnnualLeaveBalanceSerializer(balance).data,
        "granted_minutes": granted,
        "used_minutes": max(granted - total, 0),
        "remaining_minutes": total,
    }


class AnnualLeaveOverviewEndpoint(BaseAPIView):
    def get(self, request, slug):
        current_workspace = workspace(slug)
        employee = AnnualLeaveService.member(current_workspace, request.user.id)
        year = year_param(request, current_workspace)
        period = AnnualLeavePeriod.objects.filter(workspace=current_workspace, year=year).first()
        balance = (
            AnnualLeaveBalance.objects.filter(period=period, employee=employee).select_related("period").first()
            if period
            else None
        )
        pending = (
            AnnualLeaveRequest.objects.filter(
                employee=employee, status=AnnualLeaveRequest.Status.PENDING, days__balance__period__year=year
            ).aggregate(total=Sum("days__minutes"))["total"]
            or 0
        )
        result = (
            balance_data(balance)
            if balance
            else {
                "granted_minutes": 0,
                "used_minutes": 0,
                "remaining_minutes": 0,
                "day_minutes_snapshot": period.default_day_minutes if period else 0,
            }
        )
        return Response(
            {
                "year": year,
                "period": AnnualLeavePeriodSerializer(period).data if period else None,
                **result,
                "pending_minutes": pending,
            }
        )


class AnnualLeavePeriodsEndpoint(BaseAPIView):
    def get(self, request, slug):
        current_workspace = workspace(slug)
        AnnualLeaveService.member(current_workspace, request.user.id)
        return Response(
            AnnualLeavePeriodSerializer(AnnualLeavePeriod.objects.filter(workspace=current_workspace), many=True).data
        )

    def post(self, request, slug):
        current_workspace = workspace(slug)
        actor = AnnualLeaveService.member(current_workspace, request.user.id)
        if not AnnualLeaveService.is_admin(actor):
            return Response(
                {"detail": "Only workspace admins can open a leave period."}, status=status.HTTP_403_FORBIDDEN
            )
        try:
            year, minutes = int(request.data["year"]), int(request.data["default_day_minutes"])
        except (KeyError, TypeError, ValueError):
            return Response(
                {"detail": "year and default_day_minutes are required integers."}, status=status.HTTP_400_BAD_REQUEST
            )
        if year < 2000 or year > 9999:
            return Response({"detail": "year must be between 2000 and 9999."}, status=status.HTTP_400_BAD_REQUEST)
        if minutes < AnnualLeaveService.MINUTE_STEP or minutes > 1440 or minutes % AnnualLeaveService.MINUTE_STEP:
            return Response(
                {"detail": "default_day_minutes must be 30 to 1440 minutes in 30-minute steps."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if AnnualLeavePeriod.objects.filter(workspace=current_workspace, year=year).exists():
            return Response({"detail": "This leave period already exists."}, status=status.HTTP_400_BAD_REQUEST)
        period = AnnualLeavePeriod.objects.create(
            workspace=current_workspace,
            year=year,
            default_day_minutes=minutes,
            timezone_name=current_workspace.timezone,
            created_by_id=request.user.id,
        )
        return Response(AnnualLeavePeriodSerializer(period).data, status=status.HTTP_201_CREATED)


class AnnualLeavePeriodDetailEndpoint(BaseAPIView):
    def patch(self, request, slug, pk):
        current_workspace = workspace(slug)
        actor = AnnualLeaveService.member(current_workspace, request.user.id)
        if not AnnualLeaveService.is_admin(actor):
            return Response(
                {"detail": "Only workspace admins can update a leave period."}, status=status.HTTP_403_FORBIDDEN
            )
        period = get_object_or_404(AnnualLeavePeriod, pk=pk, workspace=current_workspace)
        if "default_day_minutes" in request.data:
            value = int(request.data["default_day_minutes"])
            if value < AnnualLeaveService.MINUTE_STEP or value > 1440 or value % AnnualLeaveService.MINUTE_STEP:
                return Response(
                    {"detail": "default_day_minutes must be 30 to 1440 minutes in 30-minute steps."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if AnnualLeaveBalance.objects.filter(period=period).exists():
                return Response(
                    {"detail": "The day conversion is locked after leave is granted."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            period.default_day_minutes = value
        period.save(update_fields=["default_day_minutes", "updated_at", "updated_by"])
        return Response(AnnualLeavePeriodSerializer(period).data)


class AnnualLeavePeriodCloseEndpoint(BaseAPIView):
    def post(self, request, slug, pk):
        current_workspace = workspace(slug)
        actor = AnnualLeaveService.member(current_workspace, request.user.id)
        if not AnnualLeaveService.is_admin(actor):
            return Response(
                {"detail": "Only workspace admins can close a leave period."}, status=status.HTTP_403_FORBIDDEN
            )
        period = get_object_or_404(AnnualLeavePeriod, pk=pk, workspace=current_workspace)
        period.status = AnnualLeavePeriod.Status.CLOSED
        period.save(update_fields=["status", "updated_at", "updated_by"])
        return Response(AnnualLeavePeriodSerializer(period).data)


class AnnualLeaveRequestEndpoint(BaseAPIView):
    def get(self, request, slug):
        current_workspace = workspace(slug)
        actor = AnnualLeaveService.member(current_workspace, request.user.id)
        query = Q(employee=actor) | Q(
            employee_id__in=AnnualLeaveManagerAssignment.objects.filter(manager=actor).values("employee_id")
        )
        if AnnualLeaveService.is_admin(actor):
            query = Q()
        requests = (
            AnnualLeaveRequest.objects.filter(query)
            .select_related("employee__member")
            .prefetch_related("days")
            .distinct()
        )
        if request.query_params.get("year"):
            requests = requests.filter(days__balance__period__year=int(request.query_params["year"])).distinct()
        if request.query_params.get("status"):
            requests = requests.filter(status=request.query_params["status"])
        return Response(AnnualLeaveRequestSerializer(requests, many=True).data)

    def post(self, request, slug):
        current_workspace = workspace(slug)
        employee = AnnualLeaveService.member(current_workspace, request.user.id)
        leave_request = AnnualLeaveService.create_request(
            current_workspace, employee, request.user, request.data.get("days")
        )
        leave_request = (
            AnnualLeaveRequest.objects.select_related("employee__member")
            .prefetch_related("days")
            .get(pk=leave_request.id)
        )
        return Response(AnnualLeaveRequestSerializer(leave_request).data, status=status.HTTP_201_CREATED)


class AnnualLeaveRequestPreviewEndpoint(BaseAPIView):
    def post(self, request, slug):
        current_workspace = workspace(slug)
        AnnualLeaveService.member(current_workspace, request.user.id)
        return Response(AnnualLeaveService.preview(current_workspace, request.data.get("days")))


class AnnualLeaveRequestDetailEndpoint(BaseAPIView):
    def get(self, request, slug, pk):
        current_workspace = workspace(slug)
        actor = AnnualLeaveService.member(current_workspace, request.user.id)
        leave_request = get_object_or_404(
            AnnualLeaveRequest.objects.select_related("employee__member").prefetch_related("days"), pk=pk
        )
        if leave_request.employee_id != actor.id and not (
            AnnualLeaveService.is_admin(actor) or AnnualLeaveService.manages(actor, leave_request.employee)
        ):
            return Response({"detail": "You do not have access to this request."}, status=status.HTTP_403_FORBIDDEN)
        return Response(AnnualLeaveRequestSerializer(leave_request).data)


class AnnualLeaveRequestActionEndpoint(BaseAPIView):
    def post(self, request, slug, pk, action):
        current_workspace = workspace(slug)
        AnnualLeaveService.member(current_workspace, request.user.id)
        if action == "approve":
            result = AnnualLeaveService.approve(pk, request.user)
        elif action == "reject":
            result = AnnualLeaveService.reject(pk, request.user, str(request.data.get("reason", "")))
        elif action == "cancel":
            result = AnnualLeaveService.cancel(pk, request.user, str(request.data.get("reason", "")))
        else:
            return Response({"detail": "Unsupported request action."}, status=status.HTTP_404_NOT_FOUND)
        result = (
            AnnualLeaveRequest.objects.select_related("employee__member").prefetch_related("days").get(pk=result.id)
        )
        return Response(AnnualLeaveRequestSerializer(result).data)


class AnnualLeaveBalanceEndpoint(BaseAPIView):
    def get(self, request, slug):
        current_workspace = workspace(slug)
        actor = AnnualLeaveService.member(current_workspace, request.user.id)
        query = Q(employee=actor) | Q(
            employee_id__in=AnnualLeaveManagerAssignment.objects.filter(manager=actor).values("employee_id")
        )
        if AnnualLeaveService.is_admin(actor):
            query = Q()
        balances = (
            AnnualLeaveBalance.objects.filter(
                period__workspace=current_workspace, period__year=year_param(request, current_workspace)
            )
            .filter(query)
            .select_related("employee__member", "period")
        )
        return Response([balance_data(balance) for balance in balances])

    def post(self, request, slug, action):
        current_workspace = workspace(slug)
        try:
            employee = WorkspaceMember.objects.get(
                pk=request.data["employee_id"], workspace=current_workspace, is_active=True
            )
            period = AnnualLeaveService.period(current_workspace, int(request.data["year"]), open_only=True)
            minutes = int(request.data["minutes"])
        except (KeyError, TypeError, ValueError, WorkspaceMember.DoesNotExist):
            return Response(
                {"detail": "employee_id, year and minutes are required."}, status=status.HTTP_400_BAD_REQUEST
            )
        if action not in {"grant", "adjust"}:
            return Response({"detail": "Unsupported balance action."}, status=status.HTTP_404_NOT_FOUND)
        balance = AnnualLeaveService.grant(
            current_workspace,
            employee,
            request.user,
            period,
            minutes,
            str(request.data.get("reason", "")),
            request.data.get("idempotency_key"),
            action == "adjust",
        )
        return Response(
            balance_data(AnnualLeaveBalance.objects.select_related("employee__member", "period").get(pk=balance.id))
        )


class AnnualLeaveLedgerEndpoint(BaseAPIView):
    def get(self, request, slug):
        current_workspace = workspace(slug)
        actor = AnnualLeaveService.member(current_workspace, request.user.id)
        query = Q(balance__employee=actor) | Q(
            balance__employee_id__in=AnnualLeaveManagerAssignment.objects.filter(manager=actor).values("employee_id")
        )
        if AnnualLeaveService.is_admin(actor):
            query = Q()
        entries = (
            AnnualLeaveLedgerEntry.objects.filter(
                balance__period__workspace=current_workspace,
                balance__period__year=year_param(request, current_workspace),
            )
            .filter(query)
            .select_related("actor", "balance", "request")
        )
        return Response(AnnualLeaveLedgerEntrySerializer(entries, many=True).data)


class AnnualLeaveManagerAssignmentEndpoint(BaseAPIView):
    def get(self, request, slug):
        current_workspace = workspace(slug)
        actor = AnnualLeaveService.member(current_workspace, request.user.id)
        query = Q() if AnnualLeaveService.is_admin(actor) else Q(manager=actor)
        assignments = (
            AnnualLeaveManagerAssignment.objects.filter(manager__workspace=current_workspace)
            .filter(query)
            .select_related("manager__member", "employee__member")
        )
        return Response(AnnualLeaveManagerAssignmentSerializer(assignments, many=True).data)

    def post(self, request, slug):
        current_workspace = workspace(slug)
        actor = AnnualLeaveService.member(current_workspace, request.user.id)
        if not AnnualLeaveService.is_admin(actor):
            return Response(
                {"detail": "Only workspace admins can assign leave managers."}, status=status.HTTP_403_FORBIDDEN
            )
        manager = get_object_or_404(
            WorkspaceMember, pk=request.data.get("manager_id"), workspace=current_workspace, is_active=True
        )
        employee = get_object_or_404(
            WorkspaceMember, pk=request.data.get("employee_id"), workspace=current_workspace, is_active=True
        )
        assignment, _ = AnnualLeaveManagerAssignment.objects.get_or_create(
            manager=manager, employee=employee, defaults={"created_by_id": request.user.id}
        )
        return Response(AnnualLeaveManagerAssignmentSerializer(assignment).data, status=status.HTTP_201_CREATED)


class AnnualLeaveManagerAssignmentDetailEndpoint(BaseAPIView):
    def delete(self, request, slug, pk):
        current_workspace = workspace(slug)
        actor = AnnualLeaveService.member(current_workspace, request.user.id)
        if not AnnualLeaveService.is_admin(actor):
            return Response(
                {"detail": "Only workspace admins can remove leave managers."}, status=status.HTTP_403_FORBIDDEN
            )
        assignment = get_object_or_404(AnnualLeaveManagerAssignment, pk=pk, manager__workspace=current_workspace)
        assignment.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
