# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from datetime import datetime
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import F, Q, Sum
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from plane.app.serializers.annual_leave import (
    AnnualLeaveBalanceChangeSerializer,
    AnnualLeaveBalanceSerializer,
    AnnualLeaveLedgerEntrySerializer,
    AnnualLeaveManagerAssignmentSerializer,
    AnnualLeavePeriodSerializer,
    AnnualLeaveRequestEventSerializer,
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
    AnnualLeaveRequestDay,
    Workspace,
)


def balances_for(workspace, year):
    active = Q(entries__deleted_at__isnull=True)
    granted = active & Q(entries__entry_type__in=["grant", "adjustment"])
    return (
        AnnualLeaveBalance.objects.filter(
            period__workspace=workspace,
            period__year=year,
            period__deleted_at__isnull=True,
            employee__workspace=workspace,
        )
        .select_related("employee__member")
        .annotate(
            granted_minutes=Sum("entries__minutes_delta", filter=granted, default=0),
            remaining_minutes=Sum("entries__minutes_delta", filter=active, default=0),
            used_minutes=F("granted_minutes") - F("remaining_minutes"),
        )
    )


class AnnualLeaveEndpoint(BaseAPIView):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.workspace = get_object_or_404(Workspace, slug=kwargs["slug"])
        self.actor = AnnualLeaveService.member(self.workspace, request.user.id)
        self.periods = AnnualLeavePeriod.objects.filter(workspace=self.workspace)
        if request.method in ("POST", "PATCH") and not isinstance(request.data, dict):
            raise ValidationError("Expected a JSON object.")

    def year(self):
        value = self.request.query_params.get("year")
        if value is not None:
            return serializers.IntegerField(min_value=2000, max_value=9999).run_validation(value)
        default = self.periods.filter(is_default=True).first()
        return default.year if default else datetime.now(ZoneInfo(self.workspace.timezone)).year

    def require_admin(self):
        if not AnnualLeaveService.is_admin(self.actor):
            raise PermissionDenied("Only workspace admins can perform this action.")

    def lock_periods(self):
        self.require_admin()
        # The workspace row also serializes two simultaneous first-period creations.
        Workspace.objects.select_for_update(no_key=True).get(pk=self.workspace.pk)

    def assignments(self):
        members = AnnualLeaveService.members(self.workspace)
        assignments = AnnualLeaveManagerAssignment.objects.filter(manager__in=members, employee__in=members)
        return assignments if AnnualLeaveService.is_admin(self.actor) else assignments.filter(manager=self.actor)

    def requests(self):
        return (
            AnnualLeaveRequest.objects.filter(employee__workspace=self.workspace)
            .select_related("employee__member", "decided_by")
            .prefetch_related("days")
        )

    def revision(self):
        if "updated_at" in self.request.data:
            return serializers.DateTimeField().run_validation(self.request.data["updated_at"])
        return None


class AnnualLeaveOverviewEndpoint(AnnualLeaveEndpoint):
    def get(self, request, slug):
        year = self.year()
        period = self.periods.filter(year=year).first()
        default_minutes = period.default_day_minutes if period else 0
        balance = balances_for(self.workspace, year).filter(employee=self.actor).first()
        pending = AnnualLeaveRequestDay.objects.filter(
            request__employee=self.actor,
            request__status=AnnualLeaveRequest.Status.PENDING,
            request__deleted_at__isnull=True,
            balance__period=period,
        ).aggregate(total=Sum("minutes", default=0))["total"]
        return Response(
            {
                "year": year,
                "period": AnnualLeavePeriodSerializer(period).data if period else None,
                "day_minutes_snapshot": balance.day_minutes_snapshot if balance else default_minutes,
                "has_grant": bool(
                    balance and balance.entries.filter(entry_type=AnnualLeaveLedgerEntry.Kind.GRANT).exists()
                ),
                "granted_minutes": balance.granted_minutes if balance else 0,
                "used_minutes": balance.used_minutes if balance else 0,
                "remaining_minutes": balance.remaining_minutes if balance else 0,
                "pending_minutes": pending,
            }
        )


class AnnualLeavePeriodsEndpoint(AnnualLeaveEndpoint):
    def get(self, request, slug):
        return Response(AnnualLeavePeriodSerializer(self.periods, many=True).data)

    @transaction.atomic
    def post(self, request, slug):
        self.lock_periods()
        serializer = AnnualLeavePeriodSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if self.periods.filter(year=data["year"]).exists():
            raise ValidationError("This leave period already exists.")
        make_default = data.get("is_default") or not self.periods.filter(is_default=True).exists()
        if make_default:
            self.periods.filter(is_default=True).update(is_default=False)
        serializer.save(workspace=self.workspace, timezone_name=self.workspace.timezone, is_default=make_default)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class AnnualLeavePeriodDetailEndpoint(AnnualLeaveEndpoint):
    @transaction.atomic
    def patch(self, request, slug, pk):
        self.lock_periods()
        period = get_object_or_404(self.periods, pk=pk)
        serializer = AnnualLeavePeriodSerializer(period, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get("is_default"):
            self.periods.filter(is_default=True).exclude(pk=pk).update(is_default=False)
        serializer.save()
        return Response(serializer.data)


class AnnualLeavePeriodCloseEndpoint(AnnualLeaveEndpoint):
    @transaction.atomic
    def post(self, request, slug, pk):
        self.lock_periods()
        period = get_object_or_404(self.periods.select_for_update(), pk=pk)
        if period.is_default:
            raise ValidationError("Choose another default period before closing this one.")
        if AnnualLeaveRequestDay.objects.filter(
            balance__period=period, request__status=AnnualLeaveRequest.Status.PENDING, request__deleted_at__isnull=True
        ).exists():
            raise ValidationError("Resolve pending requests before closing this period.")
        period.status = AnnualLeavePeriod.Status.CLOSED
        period.save(update_fields=["status", "updated_at", "updated_by"])
        return Response(AnnualLeavePeriodSerializer(period).data)


SELF_WITHDRAWN = Q(status=AnnualLeaveRequest.Status.CANCELLED, cancelled_by_id=F("employee__member_id"))


class AnnualLeavePendingCountEndpoint(AnnualLeaveEndpoint):
    def get(self, request, slug):
        pending = (
            self.requests()
            .filter(
                employee__in=AnnualLeaveService.managed_members(self.actor), status=AnnualLeaveRequest.Status.PENDING
            )
            .exclude(employee=self.actor)
        )
        return Response({"count": pending.count()})


class AnnualLeaveRequestEndpoint(AnnualLeaveEndpoint):
    def get(self, request, slug):
        scope = request.query_params.get("scope", "mine")
        requests = self.requests().filter(days__balance__period__year=self.year(), days__deleted_at__isnull=True)
        if scope in ("approvals", "history"):
            employees = AnnualLeaveService.managed_members(self.actor)
            if not AnnualLeaveService.is_admin(self.actor) and not employees.exists():
                raise PermissionDenied("Only leave leads and workspace admins can review requests.")
            requests = requests.filter(employee__in=employees).exclude(employee=self.actor)
            if scope == "approvals":
                requests = requests.filter(status=AnnualLeaveRequest.Status.PENDING)
            else:
                requests = requests.exclude(status=AnnualLeaveRequest.Status.PENDING).exclude(SELF_WITHDRAWN)
        elif scope == "mine":
            requests = requests.filter(employee=self.actor)
        else:
            raise ValidationError("Unknown request scope.")
        if request.query_params.get("status"):
            requests = requests.filter(status=request.query_params["status"])
        return Response(AnnualLeaveRequestSerializer(requests.distinct(), many=True).data)

    def post(self, request, slug):
        result = AnnualLeaveService.create_request(
            self.workspace, self.actor, request.user, request.data.get("days"), request.data.get("reason")
        )
        return Response(AnnualLeaveRequestSerializer(result).data, status=status.HTTP_201_CREATED)


class AnnualLeaveRequestPreviewEndpoint(AnnualLeaveEndpoint):
    def post(self, request, slug):
        return Response(AnnualLeaveService.preview(self.workspace, self.actor, request.data.get("days")))


class AnnualLeaveRequestDetailEndpoint(AnnualLeaveEndpoint):
    def get(self, request, slug, pk):
        managed = Q(employee__in=AnnualLeaveService.managed_members(self.actor)) & ~SELF_WITHDRAWN
        item = get_object_or_404(self.requests().filter(Q(employee=self.actor) | managed), pk=pk)
        data = AnnualLeaveRequestSerializer(item).data
        data["timeline"] = AnnualLeaveRequestEventSerializer(item.events.select_related("actor"), many=True).data
        data["breakdown_by_year"] = AnnualLeaveService.breakdown(
            item.days.select_related("balance"), refund=item.status == AnnualLeaveRequest.Status.APPROVED
        )
        return Response(data)

    def patch(self, request, slug, pk):
        result = AnnualLeaveService.edit_request(
            pk,
            request.user,
            request.data.get("days"),
            request.data.get("reason"),
            workspace=self.workspace,
            updated_at=self.revision(),
        )
        return Response(AnnualLeaveRequestSerializer(result).data)


class AnnualLeaveRequestActionEndpoint(AnnualLeaveEndpoint):
    def post(self, request, slug, pk, action):
        reason = request.data.get("reason", "")
        updated_at = self.revision()
        if action == "approve":
            result = AnnualLeaveService.approve(pk, request.user, workspace=self.workspace, updated_at=updated_at)
        elif action == "reject":
            result = AnnualLeaveService.reject(
                pk, request.user, reason, workspace=self.workspace, updated_at=updated_at
            )
        elif action == "cancel":
            result = AnnualLeaveService.cancel(
                pk, request.user, reason, workspace=self.workspace, updated_at=updated_at
            )
        elif action == "status":
            result = AnnualLeaveService.change_status(
                pk, request.user, request.data.get("status"), reason, updated_at, workspace=self.workspace
            )
        else:
            raise NotFound("Unsupported request action.")
        return Response(AnnualLeaveRequestSerializer(result).data)


class AnnualLeaveBalanceEndpoint(AnnualLeaveEndpoint):
    def get(self, request, slug, action=None):
        if action:
            raise NotFound()
        balances = balances_for(self.workspace, self.year()).filter(
            employee__in=AnnualLeaveService.managed_members(self.actor)
        )
        return Response(AnnualLeaveBalanceSerializer(balances, many=True).data)

    def post(self, request, slug, action=None):
        if action not in {"grant", "adjust"}:
            raise NotFound("Unsupported balance action.")
        serializer = AnnualLeaveBalanceChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        employee = get_object_or_404(AnnualLeaveService.members(self.workspace), pk=data.pop("employee_id"))
        period = AnnualLeaveService.period(self.workspace, data.pop("year"), open_only=True)
        balance = AnnualLeaveService.grant(
            self.workspace, employee, request.user, period, adjustment=action == "adjust", **data
        )
        updated = balances_for(self.workspace, period.year).get(pk=balance.id)
        return Response(AnnualLeaveBalanceSerializer(updated).data)


class AnnualLeaveLedgerEndpoint(AnnualLeaveEndpoint):
    def get(self, request, slug):
        entries = AnnualLeaveLedgerEntry.objects.filter(
            balance__employee=self.actor, balance__period__workspace=self.workspace, balance__period__year=self.year()
        ).select_related("actor")
        return Response(AnnualLeaveLedgerEntrySerializer(entries, many=True).data)


class AnnualLeaveManagerAssignmentEndpoint(AnnualLeaveEndpoint):
    def get(self, request, slug):
        assignments = self.assignments().select_related("manager__member", "employee__member")
        return Response(AnnualLeaveManagerAssignmentSerializer(assignments, many=True).data)

    def post(self, request, slug):
        self.require_admin()
        members = AnnualLeaveService.members(self.workspace)
        manager = get_object_or_404(members, pk=request.data.get("manager_id"))
        employee = get_object_or_404(members, pk=request.data.get("employee_id"))
        if manager == employee:
            raise ValidationError("A leave lead cannot manage themselves.")
        assignment, _ = AnnualLeaveManagerAssignment.objects.get_or_create(manager=manager, employee=employee)
        return Response(AnnualLeaveManagerAssignmentSerializer(assignment).data, status=status.HTTP_201_CREATED)


class AnnualLeaveManagerAssignmentDetailEndpoint(AnnualLeaveEndpoint):
    def delete(self, request, slug, pk):
        self.require_admin()
        assignment = get_object_or_404(self.assignments(), pk=pk)
        assignment.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
