# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.
# ruff: noqa: E501

from collections import defaultdict
from datetime import date
from uuid import UUID

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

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
    MINUTE_STEP = 30

    @staticmethod
    def member(workspace: Workspace, user_id) -> WorkspaceMember:
        try:
            return WorkspaceMember.objects.get(workspace=workspace, member_id=user_id, is_active=True)
        except WorkspaceMember.DoesNotExist as exc:
            raise PermissionDenied("You are not an active member of this workspace.") from exc

    @staticmethod
    def is_admin(member: WorkspaceMember) -> bool:
        return member.role == ROLE.ADMIN.value

    @staticmethod
    def manages(manager: WorkspaceMember, employee: WorkspaceMember) -> bool:
        return AnnualLeaveManagerAssignment.objects.filter(manager=manager, employee=employee).exists()

    @classmethod
    def can_manage(cls, manager: WorkspaceMember, employee: WorkspaceMember) -> bool:
        return cls.is_admin(manager) or cls.manages(manager, employee)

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
    def normalize_days(cls, workspace: Workspace, raw_days) -> list[dict]:
        if not isinstance(raw_days, list) or not raw_days:
            raise ValidationError({"days": "At least one leave day is required."})
        normalized = []
        seen = set()
        for raw in raw_days:
            if not isinstance(raw, dict):
                raise ValidationError({"days": "Each leave day must be an object."})
            try:
                day = date.fromisoformat(str(raw.get("date")))
            except (TypeError, ValueError) as exc:
                raise ValidationError({"days": "Each leave day must have a valid date."}) from exc
            if day in seen:
                raise ValidationError({"days": f"The date {day.isoformat()} is repeated."})
            seen.add(day)
            current_period = cls.period(workspace, day.year, open_only=True)
            unit = raw.get("unit", AnnualLeaveRequestDay.Unit.HOURS)
            if unit == AnnualLeaveRequestDay.Unit.FULL_DAY:
                minutes = current_period.default_day_minutes
            elif unit == AnnualLeaveRequestDay.Unit.HALF_DAY:
                minutes = current_period.default_day_minutes // 2
            elif unit == AnnualLeaveRequestDay.Unit.HOURS:
                try:
                    minutes = int(raw.get("minutes"))
                except (TypeError, ValueError) as exc:
                    raise ValidationError({"days": f"Minutes are required for {day.isoformat()}."}) from exc
            else:
                raise ValidationError({"days": f"Unsupported leave unit for {day.isoformat()}."})
            if minutes <= 0 or minutes > current_period.default_day_minutes or minutes % cls.MINUTE_STEP:
                raise ValidationError({"days": f"Minutes for {day.isoformat()} are invalid."})
            normalized.append({"date": day, "period": current_period, "minutes": minutes, "unit": unit})
        return normalized

    @classmethod
    def preview(cls, workspace: Workspace, raw_days) -> dict:
        days = cls.normalize_days(workspace, raw_days)
        grouped = defaultdict(int)
        for day in days:
            grouped[day["period"].year] += day["minutes"]
        return {
            "total_minutes": sum(grouped.values()),
            "breakdown_by_year": [{"year": year, "minutes": minutes} for year, minutes in sorted(grouped.items())],
            "days": [
                {
                    "date": item["date"].isoformat(),
                    "year": item["period"].year,
                    "minutes": item["minutes"],
                    "unit": item["unit"],
                }
                for item in days
            ],
        }

    @classmethod
    @transaction.atomic
    def create_request(cls, workspace, employee, actor, raw_days):
        if actor.id != employee.member_id:
            raise PermissionDenied("You can only submit a leave request for yourself.")
        days = cls.normalize_days(workspace, raw_days)
        balances = {}
        for item in days:
            balance, _ = AnnualLeaveBalance.objects.get_or_create(
                period=item["period"],
                employee=employee,
                defaults={"day_minutes_snapshot": item["period"].default_day_minutes, "created_by_id": actor.id},
            )
            balances[item["period"].id] = balance
        request = AnnualLeaveRequest.objects.create(employee=employee, created_by_id=actor.id)
        AnnualLeaveRequestDay.objects.bulk_create(
            [
                AnnualLeaveRequestDay(
                    request=request,
                    balance=balances[item["period"].id],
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
    def _used(balance_id, exclude_request_id=None):
        query = AnnualLeaveLedgerEntry.objects.filter(balance_id=balance_id)
        if exclude_request_id:
            query = query.exclude(request_id=exclude_request_id)
        return query.aggregate(total=Sum("minutes_delta"))["total"] or 0

    @classmethod
    @transaction.atomic
    def approve(cls, request_id, actor):
        leave_request = (
            AnnualLeaveRequest.objects.select_for_update().select_related("employee__workspace").get(pk=request_id)
        )
        manager = cls.member(leave_request.employee.workspace, actor.id)
        if not cls.can_manage(manager, leave_request.employee) or manager.id == leave_request.employee_id:
            raise PermissionDenied("You do not have permission to approve this request.")
        if leave_request.status != AnnualLeaveRequest.Status.PENDING:
            raise AnnualLeaveConflict(f"This request is already {leave_request.status}.")
        days = list(
            leave_request.days.select_related("balance", "balance__period").order_by("balance__period_id", "local_date")
        )
        balances = {
            balance.id: balance
            for balance in AnnualLeaveBalance.objects.select_for_update()
            .filter(id__in=[day.balance_id for day in days])
            .order_by("id")
        }
        grouped = defaultdict(int)
        for day in days:
            grouped[day.balance_id] += day.minutes
            overlap = (
                AnnualLeaveRequestDay.objects.filter(
                    balance_id=day.balance_id,
                    local_date=day.local_date,
                    request__status=AnnualLeaveRequest.Status.APPROVED,
                )
                .exclude(request_id=leave_request.id)
                .aggregate(total=Sum("minutes"))["total"]
                or 0
            )
            if overlap + day.minutes > day.balance.day_minutes_snapshot:
                raise ValidationError(f"The leave request overlaps an approved request on {day.local_date}.")
        for balance_id, minutes in grouped.items():
            if cls._used(balance_id, leave_request.id) < minutes:
                raise ValidationError("The employee does not have enough leave balance.")
        for balance_id, minutes in grouped.items():
            AnnualLeaveLedgerEntry.objects.create(
                balance=balances[balance_id],
                request=leave_request,
                entry_type=AnnualLeaveLedgerEntry.Kind.DEDUCTION,
                minutes_delta=-minutes,
                actor=actor,
                created_by_id=actor.id,
            )
        leave_request.status = AnnualLeaveRequest.Status.APPROVED
        leave_request.decided_at = timezone.now()
        leave_request.decided_by_id = actor.id
        leave_request.save(update_fields=["status", "decided_at", "decided_by", "updated_at", "updated_by"])
        return leave_request

    @classmethod
    @transaction.atomic
    def reject(cls, request_id, actor, reason=""):
        leave_request = (
            AnnualLeaveRequest.objects.select_for_update().select_related("employee__workspace").get(pk=request_id)
        )
        manager = cls.member(leave_request.employee.workspace, actor.id)
        if not cls.can_manage(manager, leave_request.employee):
            raise PermissionDenied("You do not have permission to reject this request.")
        if leave_request.status != AnnualLeaveRequest.Status.PENDING:
            raise AnnualLeaveConflict(f"This request is already {leave_request.status}.")
        leave_request.status = AnnualLeaveRequest.Status.REJECTED
        leave_request.rejection_reason = reason
        leave_request.decided_at = timezone.now()
        leave_request.decided_by_id = actor.id
        leave_request.save(
            update_fields=["status", "rejection_reason", "decided_at", "decided_by", "updated_at", "updated_by"]
        )
        return leave_request

    @classmethod
    @transaction.atomic
    def cancel(cls, request_id, actor, reason=""):
        leave_request = (
            AnnualLeaveRequest.objects.select_for_update().select_related("employee__workspace").get(pk=request_id)
        )
        manager = cls.member(leave_request.employee.workspace, actor.id)
        if actor.id != leave_request.employee.member_id and not cls.can_manage(manager, leave_request.employee):
            raise PermissionDenied("You do not have permission to cancel this request.")
        if leave_request.status not in {AnnualLeaveRequest.Status.PENDING, AnnualLeaveRequest.Status.APPROVED}:
            raise AnnualLeaveConflict(f"This request is already {leave_request.status}.")
        if leave_request.status == AnnualLeaveRequest.Status.APPROVED:
            refunds = defaultdict(int)
            for day in leave_request.days.select_related("balance"):
                refunds[day.balance_id] += day.minutes
            for balance_id, minutes in refunds.items():
                AnnualLeaveLedgerEntry.objects.create(
                    balance_id=balance_id,
                    request=leave_request,
                    entry_type=AnnualLeaveLedgerEntry.Kind.REFUND,
                    minutes_delta=minutes,
                    actor=actor,
                    created_by_id=actor.id,
                )
        leave_request.status = AnnualLeaveRequest.Status.CANCELLED
        leave_request.cancelled_at = timezone.now()
        leave_request.cancelled_by_id = actor.id
        leave_request.cancellation_reason = reason
        leave_request.save(
            update_fields=["status", "cancelled_at", "cancelled_by", "cancellation_reason", "updated_at", "updated_by"]
        )
        return leave_request

    @classmethod
    @transaction.atomic
    def grant(cls, workspace, employee, actor, period, minutes, reason="", key=None, adjustment=False):
        manager = cls.member(workspace, actor.id)
        if not cls.can_manage(manager, employee):
            raise PermissionDenied("You do not have permission to manage this employee's leave balance.")
        if period.workspace_id != workspace.id or period.status != AnnualLeavePeriod.Status.OPEN:
            raise ValidationError("The leave period must be open in this workspace.")
        if minutes == 0 or minutes % cls.MINUTE_STEP or (not adjustment and minutes < 0):
            raise ValidationError("Minutes must use 30-minute steps for a balance change.")
        if key:
            try:
                key = UUID(str(key))
            except (TypeError, ValueError) as exc:
                raise ValidationError("idempotency_key must be a UUID.") from exc
        balance, _ = AnnualLeaveBalance.objects.select_for_update().get_or_create(
            period=period,
            employee=employee,
            defaults={"day_minutes_snapshot": period.default_day_minutes, "created_by_id": actor.id},
        )
        if key and AnnualLeaveLedgerEntry.objects.filter(balance=balance, idempotency_key=key).exists():
            return balance
        if (
            not adjustment
            and AnnualLeaveLedgerEntry.objects.filter(
                balance=balance, entry_type=AnnualLeaveLedgerEntry.Kind.GRANT
            ).exists()
        ):
            raise ValidationError("The initial grant already exists for this employee and year.")
        if adjustment and not reason.strip():
            raise ValidationError("A reason is required for a balance adjustment.")
        AnnualLeaveLedgerEntry.objects.create(
            balance=balance,
            entry_type=AnnualLeaveLedgerEntry.Kind.ADJUSTMENT if adjustment else AnnualLeaveLedgerEntry.Kind.GRANT,
            minutes_delta=minutes,
            actor=actor,
            reason=reason,
            idempotency_key=key,
            created_by_id=actor.id,
        )
        return balance
