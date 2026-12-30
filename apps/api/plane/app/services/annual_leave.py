# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from collections import defaultdict
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404

from plane.app.serializers.annual_leave import AnnualLeaveDayInputSerializer
from plane.app.services.annual_leave_calendar import (
    calculate_range,
    expand_days,
    parse_hhmm,
    request_years,
)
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
    def normalize_days(cls, workspace, employee, raw_days, *, submitting=False, exclude_request_id=None):
        periods = cls._open_periods(workspace, request_years(raw_days), submitting)
        serializer = AnnualLeaveDayInputSerializer(data=expand_days(raw_days, periods), many=True, allow_empty=False)
        serializer.is_valid(raise_exception=True)
        items = serializer.validated_data
        if len({item["date"] for item in items}) != len(items):
            raise ValidationError("Enter each leave date only once.")

        granted = AnnualLeaveBalance.objects.filter(
            id__in=AnnualLeaveBalance.objects.filter(
                employee=employee,
                period__in=periods.values(),
                entries__entry_type=AnnualLeaveLedgerEntry.Kind.GRANT,
                entries__deleted_at__isnull=True,
            ).values("id")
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
                AnnualLeaveRequestDay(
                    balance=balance, local_date=date, minutes=item["minutes"], unit=item["unit"], segments=[]
                )
            )
        if submitting and any(row["after_minutes"] < 0 for row in cls.breakdown(days)):
            raise ValidationError("The employee does not have enough leave balance.")
        cls._check_overlaps(days, exclude_request_id=exclude_request_id)
        return days

    @staticmethod
    def _years_for_range(from_date, to_date):
        return set(range(from_date.year, to_date.year + 1))

    @classmethod
    def _range_days(cls, workspace, employee, payload, *, submitting=False, exclude_request_id=None):
        date_field = serializers.DateField()
        from_date = date_field.run_validation(payload.get("from_date"))
        to_date = date_field.run_validation(payload.get("to_date"))
        from_time_value = payload.get("from_time")
        to_time_value = payload.get("to_time")
        from_time = parse_hhmm(from_time_value)
        to_time = parse_hhmm(to_time_value)
        if from_date > to_date:
            raise ValidationError("The end date must be on or after the start date.")
        periods = cls._open_periods(workspace, cls._years_for_range(from_date, to_date), submitting)
        calculated = calculate_range(from_date, from_time_value, to_date, to_time_value, periods)
        granted = AnnualLeaveBalance.objects.filter(
            id__in=AnnualLeaveBalance.objects.filter(
                employee=employee,
                period__in=periods.values(),
                entries__entry_type=AnnualLeaveLedgerEntry.Kind.GRANT,
                entries__deleted_at__isnull=True,
            ).values("id")
        )
        if submitting:
            granted = granted.order_by("period_id").select_for_update(of=("self",))
        balances = {balance.period_id: balance for balance in granted}
        segments_by_date = defaultdict(list)
        minutes_by_date = defaultdict(int)
        for segment in calculated["segments"]:
            date = date_field.run_validation(segment["date"])
            segments_by_date[date].append(segment)
            minutes_by_date[date] += segment["minutes"]
        days = []
        for date, segments in sorted(segments_by_date.items()):
            period = periods.get(date.year)
            balance = balances.get(period.id if period else None)
            if balance is None:
                raise ValidationError(f"You have not been granted leave for {date.year}.")
            if minutes_by_date[date] > balance.day_minutes_snapshot:
                raise ValidationError(f"The selected time on {date} exceeds one leave day.")
            days.append(
                AnnualLeaveRequestDay(
                    balance=balance,
                    local_date=date,
                    minutes=minutes_by_date[date],
                    unit=AnnualLeaveRequestDay.Unit.HOURS,
                    segments=segments,
                )
            )
        if not days:
            raise ValidationError("The selected range contains no working time.")
        if submitting and any(row["after_minutes"] < 0 for row in cls.breakdown(days)):
            raise ValidationError("The employee does not have enough leave balance.")
        cls._check_overlaps(days, exclude_request_id=exclude_request_id)
        snapshot = {
            str(year): {
                "work_start": periods[year].work_start,
                "lunch_start": periods[year].lunch_start,
                "lunch_end": periods[year].lunch_end,
                "work_end": periods[year].work_end,
            }
            for year in sorted(periods)
        }
        return (
            days,
            snapshot,
            {
                "from_date": from_date,
                "from_time": f"{from_time // 60:02d}:{from_time % 60:02d}",
                "to_date": to_date,
                "to_time": f"{to_time // 60:02d}:{to_time % 60:02d}",
            },
        )

    @classmethod
    def _check_overlaps(cls, days, *, exclude_request_id=None):
        if not days:
            return
        dates = [day.local_date for day in days]
        balance_ids = [day.balance_id for day in days]
        query = AnnualLeaveRequestDay.objects.filter(
            balance_id__in=balance_ids,
            local_date__in=dates,
            request__status=AnnualLeaveRequest.Status.APPROVED,
            request__deleted_at__isnull=True,
            deleted_at__isnull=True,
        ).select_related("request")
        if exclude_request_id:
            query = query.exclude(request_id=exclude_request_id)
        current = {(day.balance_id, day.local_date): day for day in days}
        for existing in query:
            incoming = current.get((existing.balance_id, existing.local_date))
            if incoming is None:
                continue
            # Legacy requests can share a date under the old daily-cap rule.
            if not incoming.segments and not existing.segments:
                continue
            # A ranged request cannot safely overlap a legacy request with unknown times.
            if not incoming.segments and not existing.segments:
                # Legacy V3 requests may contain multiple hour entries on one date.
                # Their original payload has no interval data to compare.
                continue
            if not incoming.segments or not existing.segments:
                raise ValidationError(f"The leave request overlaps an approved request on {existing.local_date}.")
            incoming_intervals = [
                (item["start_minute"], item["end_minute"]) if isinstance(item, dict) else item
                for item in incoming.segments
            ]
            existing_intervals = [
                (item["start_minute"], item["end_minute"]) if isinstance(item, dict) else item
                for item in existing.segments
            ]
            for start, end in incoming_intervals:
                if any(start < old_end and old_start < end for old_start, old_end in existing_intervals):
                    raise ValidationError(f"The leave request overlaps an approved request on {existing.local_date}.")

    @classmethod
    def _payload(cls, raw_days, reason):
        if isinstance(raw_days, dict):
            payload = dict(raw_days)
            supplied_reason = payload.pop("reason", reason)
            has_days = "days" in payload
            range_fields = {"from_date", "from_time", "to_date", "to_time"}
            has_range = bool(range_fields.intersection(payload))
            if has_days and has_range:
                raise ValidationError("Do not mix days with a time range.")
            if has_days:
                return "legacy", payload["days"], supplied_reason, payload
            if not range_fields.issubset(payload):
                raise ValidationError("from_date, from_time, to_date and to_time are required.")
            return "range", payload, supplied_reason, payload
        return "legacy", raw_days, reason, {"days": raw_days}

    @classmethod
    def _same_range(cls, request, payload, reason):
        return (
            request.from_date is not None
            and str(request.from_date) == str(payload.get("from_date"))
            and request.from_time == payload.get("from_time")
            and str(request.to_date) == str(payload.get("to_date"))
            and request.to_time == payload.get("to_time")
            and request.reason == cls._reason(reason)
        )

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
        mode, value, reason, payload = cls._payload(raw_days, "")
        if mode == "range":
            days, _, metadata = cls._range_days(workspace, employee, payload)
        else:
            days = cls.normalize_days(workspace, employee, value)
            metadata = {}
        return {
            **metadata,
            "total_minutes": sum(day.minutes for day in days),
            "breakdown_by_year": cls.breakdown(days),
            "days": [
                {
                    "date": day.local_date.isoformat(),
                    "year": day.local_date.year,
                    "minutes": day.minutes,
                    "unit": day.unit,
                    "segments": day.segments,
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
    def create_request(cls, workspace, employee, actor, raw_days=None, reason=None):
        if cls.member(workspace, actor.id).id != employee.id:
            raise PermissionDenied("You can only submit a leave request for yourself.")
        mode, value, reason, payload = cls._payload(raw_days, reason)
        request = AnnualLeaveRequest(employee=employee, created_by=actor)
        return cls._submit(request, actor, mode, value, reason, payload)

    @classmethod
    @transaction.atomic
    def edit_request(cls, request_id, actor, raw_days=None, reason=None, *, workspace=None, updated_at=None):
        request = cls._locked_request(request_id, workspace)
        if cls.member(request.employee.workspace, actor.id).id != request.employee_id:
            raise PermissionDenied("Only the employee can edit a request.")
        cls._check_revision(request, updated_at)
        if request.status != AnnualLeaveRequest.Status.PENDING:
            raise AnnualLeaveConflict("Only pending requests can be edited.")
        mode, value, reason, payload = cls._payload(raw_days, reason)
        return cls._submit(request, actor, mode, value, reason, payload, editing=True)

    @classmethod
    def _submit(cls, request, actor, mode, value, reason, payload, *, editing=False):
        reason = cls._reason(reason)
        previous = request.status if editing else None
        preserve = editing and mode == "range" and cls._same_range(request, payload, reason)
        if preserve:
            days = list(request.days.all())
            snapshot = request.working_hours_snapshot
            metadata = {
                "from_date": request.from_date,
                "from_time": request.from_time,
                "to_date": request.to_date,
                "to_time": request.to_time,
            }
        elif mode == "range":
            days, snapshot, metadata = cls._range_days(
                request.employee.workspace, request.employee, payload, submitting=True, exclude_request_id=request.id
            )
        else:
            days = cls.normalize_days(
                request.employee.workspace, request.employee, value, submitting=True, exclude_request_id=request.id
            )
            snapshot = {}
            metadata = {"from_date": None, "from_time": None, "to_date": None, "to_time": None}
        request.reason = reason
        request.working_hours_snapshot = snapshot
        for field, value in metadata.items():
            setattr(request, field, value)
        if editing:
            request.days.all().delete()
            request.updated_by = actor
        request.save(disable_auto_set_user=True)
        if not preserve:
            for day in days:
                day.request = request
                day.created_by = actor
            AnnualLeaveRequestDay.objects.bulk_create(days)
        AnnualLeaveRequestEvent.objects.create(
            request=request, actor=actor, from_status=previous, to_status=request.status, reason=reason
        )
        notify_leave(request, actor, previous)
        return request

    @classmethod
    def _deductions(cls, request):
        days = list(request.days.all())
        balances = {
            balance.id: balance
            for balance in AnnualLeaveBalance.objects.select_for_update(of=("self",))
            .filter(
                id__in={day.balance_id for day in days},
                period__workspace=request.employee.workspace,
                period__status=AnnualLeavePeriod.Status.OPEN,
            )
            .order_by("period_id")
        }
        if not days or any(day.balance_id not in balances for day in days):
            raise ValidationError("Each requested date must belong to an open leave period.")
        cls._check_overlaps(days, exclude_request_id=request.id)
        debits = defaultdict(int)
        legacy_dates = [day.local_date for day in days if not day.segments]
        if legacy_dates:
            approved = (
                AnnualLeaveRequestDay.objects.filter(
                    balance_id__in=balances,
                    local_date__in=legacy_dates,
                    request__status=AnnualLeaveRequest.Status.APPROVED,
                    request__deleted_at__isnull=True,
                    deleted_at__isnull=True,
                )
                .exclude(request_id=request.id)
                .values("balance_id", "local_date")
                .annotate(total=Sum("minutes"))
            )
            used = {(row["balance_id"], row["local_date"]): row["total"] for row in approved}
            for day in days:
                if (
                    not day.segments
                    and used.get((day.balance_id, day.local_date), 0) + day.minutes > day.balance.day_minutes_snapshot
                ):
                    raise ValidationError(f"The leave request overlaps an approved request on {day.local_date}.")
        for day in days:
            debits[day.balance_id] -= day.minutes
        for balance_id, minutes in debits.items():
            if cls.remaining(balance_id) < -minutes:
                raise ValidationError("The employee does not have enough leave balance.")
        return debits

    @staticmethod
    def _refunds(request):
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
        needs_reason = (
            (override and target not in (states.REJECTED, states.CANCELLED))
            or (target == states.REJECTED and not cls.is_admin(member))
            or (target == states.CANCELLED and not cls.is_admin(member) and not own)
        )
        reason = cls._reason(reason, required=needs_reason)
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
    def change_status(cls, request_id, actor, status, reason="", updated_at=None, *, workspace=None):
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
