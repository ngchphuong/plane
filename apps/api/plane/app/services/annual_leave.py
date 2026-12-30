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
from plane.app.services.annual_leave_calendar import expand_days, request_years
from plane.app.services.annual_leave_notifications import notify_leave
from plane.db.models import (
    AnnualLeaveBalance,
    AnnualLeaveLedgerEntry,
    AnnualLeaveManagerAssignment,
    AnnualLeavePeriod,
    AnnualLeaveRequest,
    AnnualLeaveRequestDay,
    AnnualLeaveRequestEvent,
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

    @staticmethod
    def _open_periods(workspace, years, lock):
        periods = AnnualLeavePeriod.objects.filter(
            workspace=workspace, year__in=years, status=AnnualLeavePeriod.Status.OPEN
        )
        if lock:
            # Serialize period closure with changes that introduce or approve pending dates.
            periods = periods.order_by("id").select_for_update(no_key=True)
        return {period.year: period for period in periods}

    @classmethod
    def normalize_days(cls, workspace, employee, raw_days, *, submitting=False):
        periods = cls._open_periods(workspace, request_years(raw_days), submitting)
        serializer = AnnualLeaveDayInputSerializer(data=expand_days(raw_days, periods), many=True, allow_empty=False)
        serializer.is_valid(raise_exception=True)
        items = serializer.validated_data
        if len({item["date"] for item in items}) != len(items):
            raise ValidationError("Enter each leave date only once.")

        granted = AnnualLeaveBalance.objects.filter(
            employee=employee,
            period__in=periods.values(),
            entries__entry_type=AnnualLeaveLedgerEntry.Kind.GRANT,
            entries__deleted_at__isnull=True,
        )
        if submitting:
            granted = granted.order_by("period_id").select_for_update(of=("self",))
        balances = {balance.period_id: balance for balance in granted}
        days = []
        for item in items:
            date = item["date"]
            balance = balances.get(periods[date.year].id)
            if balance is None:
                raise ValidationError(f"You have not been granted leave for {date.year}.")
            basis = balance.day_minutes_snapshot
            if item["unit"] == AnnualLeaveRequestDay.Unit.FULL_DAY:
                item["minutes"] = basis
            elif item["unit"] == AnnualLeaveRequestDay.Unit.HALF_DAY:
                item["minutes"] = basis // 2
            elif item["minutes"] > basis:
                raise ValidationError(f"Hours for {date} exceed one leave day.")
            days.append(
                AnnualLeaveRequestDay(balance=balance, local_date=date, minutes=item["minutes"], unit=item["unit"])
            )
        if submitting and any(row["after_minutes"] < 0 for row in cls.breakdown(days)):
            raise ValidationError("The employee does not have enough leave balance.")
        return days

    @staticmethod
    def remaining(balance_id):
        return AnnualLeaveLedgerEntry.objects.filter(balance_id=balance_id).aggregate(
            total=Sum("minutes_delta", default=0)
        )["total"]

    @classmethod
    def breakdown(cls, days, *, refund=False):
        totals = defaultdict(int)
        balances = {}
        for day in days:
            year = day.local_date.year
            totals[year] += day.minutes
            balances[year] = day.balance
        rows = []
        for year, minutes in sorted(totals.items()):
            balance = balances[year]
            remaining = cls.remaining(balance.id)
            rows.append(
                {
                    "year": year,
                    "minutes": minutes,
                    "day_minutes_snapshot": balance.day_minutes_snapshot,
                    "remaining_minutes": remaining,
                    "after_minutes": remaining + minutes if refund else remaining - minutes,
                }
            )
        return rows

    @classmethod
    def preview(cls, workspace, employee, raw_days) -> dict:
        days = cls.normalize_days(workspace, employee, raw_days)
        return {
            "total_minutes": sum(day.minutes for day in days),
            "breakdown_by_year": cls.breakdown(days),
            "days": [
                {
                    "date": day.local_date.isoformat(),
                    "year": day.local_date.year,
                    "minutes": day.minutes,
                    "unit": day.unit,
                }
                for day in days
            ],
        }

    @staticmethod
    def _reason(value, *, required=True):
        if (
            not isinstance(value, str)
            or len(value.strip()) > 500
            or (required and not value.strip())
            or "\x00" in value
        ):
            raise ValidationError({"reason": "Enter a reason of up to 500 characters."})
        return value.strip()

    @staticmethod
    def _locked_request(request_id, workspace):
        requests = AnnualLeaveRequest.objects.select_for_update(of=("self",)).select_related("employee__workspace")
        if workspace is not None:
            requests = requests.filter(employee__workspace=workspace)
        return get_object_or_404(requests, pk=request_id)

    @staticmethod
    def _check_revision(request, updated_at):
        if updated_at is not None and request.updated_at != updated_at:
            raise AnnualLeaveConflict("The request has changed. Refresh and try again.")

    @classmethod
    @transaction.atomic
    def create_request(cls, workspace, employee, actor, raw_days, reason):
        if cls.member(workspace, actor.id).id != employee.id:
            raise PermissionDenied("You can only submit a leave request for yourself.")
        request = AnnualLeaveRequest(employee=employee, created_by=actor)
        return cls._submit(request, actor, raw_days, reason)

    @classmethod
    @transaction.atomic
    def edit_request(cls, request_id, actor, raw_days, reason, *, workspace=None, updated_at=None):
        request = cls._locked_request(request_id, workspace)
        if cls.member(request.employee.workspace, actor.id).id != request.employee_id:
            raise PermissionDenied("Only the employee can edit a request.")
        cls._check_revision(request, updated_at)
        if request.status != AnnualLeaveRequest.Status.PENDING:
            raise AnnualLeaveConflict("Only pending requests can be edited.")
        return cls._submit(request, actor, raw_days, reason, editing=True)

    @classmethod
    def _submit(cls, request, actor, raw_days, reason, *, editing=False):
        request.reason = cls._reason(reason)
        days = cls.normalize_days(request.employee.workspace, request.employee, raw_days, submitting=True)
        previous = request.status if editing else None
        if editing:
            request.days.all().delete()
            request.updated_by = actor
        request.save(disable_auto_set_user=True)
        for day in days:
            day.request = request
            day.created_by = actor
        AnnualLeaveRequestDay.objects.bulk_create(days)
        AnnualLeaveRequestEvent.objects.create(
            request=request, actor=actor, from_status=previous, to_status=request.status, reason=request.reason
        )
        notify_leave(request, actor, previous)
        return request

    @classmethod
    def _deductions(cls, request):
        days = list(request.days.all())
        # Validate saved durations against the current calendar and locked balances.
        raw = [{"date": day.local_date.isoformat(), "minutes": day.minutes} for day in days]
        checked = cls.normalize_days(request.employee.workspace, request.employee, raw, submitting=True)
        if any(day.balance_id != current.balance_id for day, current in zip(days, checked, strict=True)):
            raise ValidationError("The original balance is no longer available.")
        # Durations have no start time. Enforce a single day maximum per date.
        approved_days = (
            AnnualLeaveRequestDay.objects.filter(
                balance_id__in={day.balance_id for day in checked},
                local_date__in=[day.local_date for day in checked],
                request__status=AnnualLeaveRequest.Status.APPROVED,
                request__deleted_at__isnull=True,
            )
            .values("local_date")
            .annotate(total=Sum("minutes"))
        )
        used = {row["local_date"]: row["total"] for row in approved_days}
        debits = defaultdict(int)
        for day in checked:
            if used.get(day.local_date, 0) + day.minutes > day.balance.day_minutes_snapshot:
                raise ValidationError(f"The leave request overlaps an approved request on {day.local_date}.")
            debits[day.balance_id] -= day.minutes
        return debits

    @staticmethod
    def _refunds(request):
        # Earlier approval cycles may have involved other years. Refund only outstanding debits.
        totals = request.entries.values("balance_id").annotate(net=Sum("minutes_delta")).filter(net__lt=0)
        credits = {row["balance_id"]: -row["net"] for row in totals}
        list(AnnualLeaveBalance.objects.select_for_update().filter(id__in=credits).order_by("period_id"))
        return credits

    @classmethod
    @transaction.atomic
    def _transition(cls, request_id, actor, target, reason, workspace, updated_at, *, override=False):
        states = AnnualLeaveRequest.Status
        request = cls._locked_request(request_id, workspace)
        previous = request.status
        member = cls.member(request.employee.workspace, actor.id)
        own = member.id == request.employee_id
        if own:
            if override or target != states.CANCELLED:
                raise PermissionDenied("You cannot review your own leave request.")
        elif not cls.managed_members(member).filter(pk=request.employee_id).exists():
            raise PermissionDenied("You do not manage this employee.")
        elif (override or target == states.CANCELLED) and not cls.is_admin(member):
            raise PermissionDenied("Only admins may change a decision or cancel another employee's request.")
        if target not in states.values:
            raise ValidationError("Unknown request status.")
        if override and updated_at is None:
            raise ValidationError({"updated_at": "A request version is required."})
        cls._check_revision(request, updated_at)
        if previous == states.CANCELLED or previous == target:
            raise AnnualLeaveConflict(f"This request is already {previous}.")
        if (
            not override
            and previous != states.PENDING
            and not (previous == states.APPROVED and target == states.CANCELLED and not own)
        ):
            raise AnnualLeaveConflict("Only pending requests can be reviewed or withdrawn.")
        reason = cls._reason(
            reason, required=override or target == states.REJECTED or (target == states.CANCELLED and not own)
        )
        if target == states.PENDING:
            years = {day.local_date.year for day in request.days.all()}
            if len(cls._open_periods(request.employee.workspace, years, True)) != len(years):
                raise ValidationError("Reopening requires open leave periods.")

        changes = {}
        if target == states.APPROVED:
            changes = cls._deductions(request)
        elif previous == states.APPROVED:
            changes = cls._refunds(request)
        request.status = target
        if target == states.CANCELLED:
            request.cancelled_at = timezone.now()
            request.cancelled_by = actor
            request.cancellation_reason = reason
        else:
            request.decided_at = None if target == states.PENDING else timezone.now()
            request.decided_by = None if target == states.PENDING else actor
            request.rejection_reason = reason if target == states.REJECTED else ""
        request.updated_by = actor
        request.save(disable_auto_set_user=True)
        event = AnnualLeaveRequestEvent.objects.create(
            request=request, actor=actor, from_status=previous, to_status=target, reason=reason
        )
        kind = AnnualLeaveLedgerEntry.Kind
        for balance_id, minutes in changes.items():
            AnnualLeaveLedgerEntry.objects.create(
                balance_id=balance_id,
                request=request,
                event=event,
                entry_type=kind.DEDUCTION if minutes < 0 else kind.REFUND,
                minutes_delta=minutes,
                actor=actor,
                reason=reason,
            )
        notify_leave(request, actor, previous)
        return request

    @classmethod
    def approve(cls, request_id, actor, *, workspace=None, updated_at=None):
        return cls._transition(request_id, actor, AnnualLeaveRequest.Status.APPROVED, "", workspace, updated_at)

    @classmethod
    def reject(cls, request_id, actor, reason="", *, workspace=None, updated_at=None):
        return cls._transition(request_id, actor, AnnualLeaveRequest.Status.REJECTED, reason, workspace, updated_at)

    @classmethod
    def cancel(cls, request_id, actor, reason="", *, workspace=None, updated_at=None):
        return cls._transition(request_id, actor, AnnualLeaveRequest.Status.CANCELLED, reason, workspace, updated_at)

    @classmethod
    def change_status(cls, request_id, actor, status, reason, updated_at, *, workspace=None):
        return cls._transition(request_id, actor, status, reason, workspace, updated_at, override=True)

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
