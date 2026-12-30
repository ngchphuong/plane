# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from collections import defaultdict
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404

from plane.app.serializers.annual_leave import AnnualLeaveDayInputSerializer
from plane.db.models import (
    AnnualLeaveBalance,
    AnnualLeaveLedgerEntry,
    AnnualLeaveManagerAssignment,
    AnnualLeavePeriod,
    AnnualLeaveRequest,
    AnnualLeaveRequestDay,
    Workspace,
    WorkspaceMember,
)
from plane.utils.permissions.base import ROLE


class AnnualLeaveConflict(APIException):
    status_code = 409
    default_code = "annual_leave_conflict"
    default_detail = "The annual leave request has already been processed."


class AnnualLeaveService:
    @staticmethod
    def members(workspace: Workspace):
        return WorkspaceMember.objects.filter(
            workspace=workspace,
            is_active=True,
            member__is_active=True,
            member__is_bot=False,
            role__in=(ROLE.ADMIN.value, ROLE.MEMBER.value),
        )

    @classmethod
    def member(cls, workspace: Workspace, user_id) -> WorkspaceMember:
        try:
            return cls.members(workspace).get(member_id=user_id)
        except WorkspaceMember.DoesNotExist as exc:
            raise PermissionDenied("Annual leave requires an active workspace member or admin.") from exc

    @staticmethod
    def is_admin(member: WorkspaceMember) -> bool:
        return member.role == ROLE.ADMIN.value

    @classmethod
    def managed_members(cls, manager: WorkspaceMember):
        members = cls.members(manager.workspace)
        if cls.is_admin(manager):
            return members
        reports = AnnualLeaveManagerAssignment.objects.filter(manager=manager).values("employee_id")
        return members.filter(id__in=reports)

    @staticmethod
    def period(workspace: Workspace, year: int, open_only: bool = False) -> AnnualLeavePeriod:
        query = AnnualLeavePeriod.objects.filter(workspace=workspace, year=year)
        if open_only:
            query = query.filter(status=AnnualLeavePeriod.Status.OPEN)
        try:
            return query.get()
        except AnnualLeavePeriod.DoesNotExist as exc:
            raise ValidationError(f"Annual leave period {year} is not available.") from exc

    @classmethod
    def normalize_days(cls, workspace, employee, raw_days, *, submitting=False):
        serializer = AnnualLeaveDayInputSerializer(data=raw_days, many=True, allow_empty=False)
        serializer.is_valid(raise_exception=True)
        days = serializer.validated_data
        years = {item["date"].year for item in days}
        if len({item["date"] for item in days}) != len(days):
            raise ValidationError("Enter each leave date only once.")

        open_periods = AnnualLeavePeriod.objects.filter(
            workspace=workspace, year__in=years, status=AnnualLeavePeriod.Status.OPEN
        )
        if submitting:
            # A concurrent close must see the pending request or complete before validation.
            open_periods = open_periods.order_by("id").select_for_update(no_key=True)
        periods = {period.year: period for period in open_periods}
        balances = {
            balance.period_id: balance
            for balance in AnnualLeaveBalance.objects.filter(
                employee=employee,
                period__in=periods.values(),
                entries__entry_type=AnnualLeaveLedgerEntry.Kind.GRANT,
                entries__deleted_at__isnull=True,
            )
        }
        for item in days:
            day = item["date"]
            if day.year not in periods:
                raise ValidationError(f"There is no open leave period for {day.year}.")
            balance = balances.get(periods[day.year].id)
            if balance is None:
                raise ValidationError(f"You have not been granted leave for {day.year}.")
            item["balance"] = balance
            basis = balance.day_minutes_snapshot
            if item["unit"] == AnnualLeaveRequestDay.Unit.FULL_DAY:
                item["minutes"] = basis
            elif item["unit"] == AnnualLeaveRequestDay.Unit.HALF_DAY:
                item["minutes"] = basis // 2
            elif item["minutes"] > basis:
                raise ValidationError(f"Hours for {day} exceed one leave day.")
        return days

    @classmethod
    def preview(cls, workspace, employee, raw_days) -> dict:
        days = cls.normalize_days(workspace, employee, raw_days)
        grouped = defaultdict(int)
        for day in days:
            grouped[day["date"].year] += day["minutes"]
        return {
            "total_minutes": sum(grouped.values()),
            "breakdown_by_year": [{"year": year, "minutes": minutes} for year, minutes in sorted(grouped.items())],
            "days": [
                {
                    "date": item["date"].isoformat(),
                    "year": item["date"].year,
                    "minutes": item["minutes"],
                    "unit": item["unit"],
                }
                for item in days
            ],
        }

    @classmethod
    @transaction.atomic
    def create_request(cls, workspace, employee, actor, raw_days):
        if cls.member(workspace, actor.id).id != employee.id:
            raise PermissionDenied("You can only submit a leave request for yourself.")
        days = cls.normalize_days(workspace, employee, raw_days, submitting=True)
        request = AnnualLeaveRequest.objects.create(employee=employee, created_by_id=actor.id)
        AnnualLeaveRequestDay.objects.bulk_create(
            [
                AnnualLeaveRequestDay(
                    request=request,
                    balance=item["balance"],
                    local_date=item["date"],
                    minutes=item["minutes"],
                    unit=item["unit"],
                    created_by_id=actor.id,
                )
                for item in days
            ]
        )
        return request

    @staticmethod
    def remaining(balance_id):
        return AnnualLeaveLedgerEntry.objects.filter(balance_id=balance_id).aggregate(
            total=Sum("minutes_delta", default=0)
        )["total"]

    @classmethod
    def _locked_request(cls, request_id, actor, workspace, *, cancelling=False):
        requests = AnnualLeaveRequest.objects.select_for_update(of=("self",)).select_related("employee__workspace")
        if workspace is not None:
            requests = requests.filter(employee__workspace=workspace)
        request = get_object_or_404(requests, pk=request_id)
        manager = cls.member(request.employee.workspace, actor.id)
        if manager.id == request.employee_id:
            if not cancelling:
                raise PermissionDenied("You cannot review your own leave request.")
        elif not cls.managed_members(manager).filter(pk=request.employee_id).exists():
            raise PermissionDenied("You do not manage this employee.")
        if request.status != AnnualLeaveRequest.Status.PENDING and not (
            cancelling and request.status == AnnualLeaveRequest.Status.APPROVED
        ):
            raise AnnualLeaveConflict(f"This request is already {request.status}.")
        return request

    @classmethod
    @transaction.atomic
    def approve(cls, request_id, actor, *, workspace=None):
        request = cls._locked_request(request_id, actor, workspace)
        days = list(request.days.all())
        # Lock in the same order across years, including distinct requests by the same employee.
        balances = {
            balance.id: balance
            for balance in AnnualLeaveBalance.objects.select_for_update(of=("self",))
            .filter(
                id__in={day.balance_id for day in days},
                employee=request.employee,
                period__workspace=request.employee.workspace,
                period__deleted_at__isnull=True,
                period__status=AnnualLeavePeriod.Status.OPEN,
            )
            .order_by("period_id")
        }
        if not days or any(day.balance_id not in balances for day in days):
            raise ValidationError("Each requested date must belong to an open leave period.")

        # The form collects durations, not time ranges. Cap approved minutes per local date.
        approved_days = (
            AnnualLeaveRequestDay.objects.filter(
                balance_id__in=balances,
                local_date__in=[day.local_date for day in days],
                request__status=AnnualLeaveRequest.Status.APPROVED,
                request__deleted_at__isnull=True,
            )
            .values("local_date")
            .annotate(total=Sum("minutes"))
        )
        used = {row["local_date"]: row["total"] for row in approved_days}
        grouped = defaultdict(int)
        for day in days:
            if used.get(day.local_date, 0) + day.minutes > balances[day.balance_id].day_minutes_snapshot:
                raise ValidationError(f"The leave request overlaps an approved request on {day.local_date}.")
            grouped[day.balance_id] += day.minutes
        for balance_id, minutes in grouped.items():
            if cls.remaining(balance_id) < minutes:
                raise ValidationError("The employee does not have enough leave balance.")
        for balance_id, minutes in grouped.items():
            AnnualLeaveLedgerEntry.objects.create(
                balance_id=balance_id,
                request=request,
                entry_type=AnnualLeaveLedgerEntry.Kind.DEDUCTION,
                minutes_delta=-minutes,
                actor=actor,
            )
        request.status = AnnualLeaveRequest.Status.APPROVED
        request.decided_at = timezone.now()
        request.decided_by = actor
        request.save(update_fields=["status", "decided_at", "decided_by", "updated_at", "updated_by"])
        return request

    @classmethod
    @transaction.atomic
    def reject(cls, request_id, actor, reason="", *, workspace=None):
        request = cls._locked_request(request_id, actor, workspace)
        request.status = AnnualLeaveRequest.Status.REJECTED
        request.rejection_reason = reason
        request.decided_at = timezone.now()
        request.decided_by = actor
        request.save(
            update_fields=["status", "rejection_reason", "decided_at", "decided_by", "updated_at", "updated_by"]
        )
        return request

    @classmethod
    @transaction.atomic
    def cancel(cls, request_id, actor, reason="", *, workspace=None):
        request = cls._locked_request(request_id, actor, workspace, cancelling=True)
        if request.status == AnnualLeaveRequest.Status.APPROVED:
            deductions = list(request.entries.filter(entry_type=AnnualLeaveLedgerEntry.Kind.DEDUCTION))
            # Refund the actual debit for each year even if conversion defaults have since changed.
            list(
                AnnualLeaveBalance.objects.select_for_update()
                .filter(id__in=[entry.balance_id for entry in deductions])
                .order_by("period_id")
            )
            for entry in deductions:
                AnnualLeaveLedgerEntry.objects.create(
                    balance_id=entry.balance_id,
                    request=request,
                    entry_type=AnnualLeaveLedgerEntry.Kind.REFUND,
                    minutes_delta=-entry.minutes_delta,
                    actor=actor,
                    reason=reason,
                )
        request.status = AnnualLeaveRequest.Status.CANCELLED
        request.cancelled_at = timezone.now()
        request.cancelled_by = actor
        request.cancellation_reason = reason
        request.save(
            update_fields=["status", "cancelled_at", "cancelled_by", "cancellation_reason", "updated_at", "updated_by"]
        )
        return request

    @classmethod
    @transaction.atomic
    def grant(
        cls, workspace, employee, actor, period, minutes=None, reason="", key=None, adjustment=False, *, days=None
    ):
        manager = cls.member(workspace, actor.id)
        if not cls.managed_members(manager).filter(pk=employee.id).exists():
            raise PermissionDenied("You do not have permission to manage this employee's leave balance.")
        if adjustment and not reason.strip():
            raise ValidationError("A reason is required for a balance adjustment.")
        if (days is None) == (minutes is None):
            raise ValidationError("Provide either days or minutes.")
        if key:
            try:
                key = UUID(str(key))
            except (TypeError, ValueError) as exc:
                raise ValidationError("idempotency_key must be a UUID.") from exc
        period = (
            AnnualLeavePeriod.objects.select_for_update()
            .filter(pk=period.id, workspace=workspace, status=AnnualLeavePeriod.Status.OPEN)
            .first()
        )
        if not period:
            raise ValidationError("The leave period must be open in this workspace.")
        balance, _ = AnnualLeaveBalance.objects.select_for_update().get_or_create(
            period=period,
            employee=employee,
            defaults={"day_minutes_snapshot": period.default_day_minutes},
        )
        granted = balance.entries.filter(entry_type=AnnualLeaveLedgerEntry.Kind.GRANT).exists()
        # The original version could create an empty balance on request submission.
        if not granted and balance.day_minutes_snapshot != period.default_day_minutes:
            balance.day_minutes_snapshot = period.default_day_minutes
            balance.save(update_fields=["day_minutes_snapshot", "updated_at", "updated_by"])
        if days is not None:
            minutes = Decimal(str(days)) * balance.day_minutes_snapshot
        if not minutes or abs(minutes) > 2_147_483_647 or minutes != int(minutes) or (not adjustment and minutes < 0):
            raise ValidationError("The amount must convert to whole minutes and an initial grant must be positive.")
        minutes = int(minutes)
        kind = AnnualLeaveLedgerEntry.Kind.ADJUSTMENT if adjustment else AnnualLeaveLedgerEntry.Kind.GRANT
        if key:
            previous = balance.entries.filter(idempotency_key=key).first()
            if previous:
                if (previous.entry_type, previous.minutes_delta, previous.actor_id, previous.reason) != (
                    kind,
                    minutes,
                    actor.id,
                    reason,
                ):
                    raise AnnualLeaveConflict("This idempotency key was already used for a different change.")
                return balance
        if not adjustment and granted:
            raise ValidationError("The initial grant already exists for this employee and year.")
        if adjustment and not granted:
            raise ValidationError("Grant leave before adjusting the balance.")
        if adjustment and cls.remaining(balance.id) + minutes < 0:
            raise ValidationError("An adjustment cannot reduce the available balance below zero.")
        AnnualLeaveLedgerEntry.objects.create(
            balance=balance,
            entry_type=kind,
            minutes_delta=minutes,
            actor=actor,
            reason=reason,
            idempotency_key=key,
        )
        return balance
