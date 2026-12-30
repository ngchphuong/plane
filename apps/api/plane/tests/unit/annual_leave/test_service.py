# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from importlib import import_module
from threading import Barrier
from uuid import uuid4

import pytest
from django.apps import apps
from django.db import connection, connections
from django.db.models import Sum
from rest_framework.exceptions import ValidationError

from plane.app.services.annual_leave import AnnualLeaveConflict, AnnualLeaveService
from plane.app.services.annual_leave_calendar import calculate_range, validate_working_hours
from plane.app.serializers.annual_leave import AnnualLeavePeriodSerializer
from plane.db.models import (
    AnnualLeaveLedgerEntry,
    AnnualLeaveManagerAssignment,
    AnnualLeavePeriod,
    AnnualLeaveRequest,
    User,
    WorkspaceMember,
)

pytestmark = [pytest.mark.unit, pytest.mark.django_db]


def make_employee(workspace, email):
    user = User.objects.create(
        email=email, username=f"annual_leave_{uuid4().hex}", first_name="Leave", last_name="Employee"
    )
    return user, WorkspaceMember.objects.create(workspace=workspace, member=user, role=15)


def make_period(workspace, year, admin):
    return AnnualLeavePeriod.objects.create(
        workspace=workspace, name=str(year), year=year, default_day_minutes=480, timezone_name="UTC", created_by=admin
    )


def remaining(balance):
    return balance.entries.aggregate(total=Sum("minutes_delta"))["total"]


def test_working_hours_defaults_and_validation_order():
    serializer = AnnualLeavePeriodSerializer(data={"year": 2027, "name": "2027", "default_day_hours": 8})
    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data["default_day_minutes"] == 480
    assert {key: serializer.validated_data[key] for key in ("work_start", "lunch_start", "lunch_end", "work_end")} == {
        "work_start": "08:00",
        "lunch_start": "12:00",
        "lunch_end": "13:00",
        "work_end": "17:00",
    }
    for fields in (
        {"work_start": "12:00", "lunch_start": "08:00", "lunch_end": "13:00", "work_end": "17:00"},
        {"work_start": "08:00", "lunch_start": "12:00", "lunch_end": "12:00", "work_end": "17:00"},
        {"work_start": "08:00", "lunch_start": "12:00", "lunch_end": "13:00", "work_end": "07:00"},
    ):
        with pytest.raises(ValidationError):
            validate_working_hours(fields)


def test_time_range_calculation_uses_lunch_and_working_days(workspace, create_user):
    period = make_period(workspace, 2027, create_user)
    periods = {2027: period}
    cases = (
        ("08:00", date(2027, 1, 5), "09:15", 75),
        ("11:30", date(2027, 1, 5), "13:30", 60),
        ("08:00", date(2027, 1, 5), "17:00", 480),
        ("16:00", date(2027, 1, 5), "09:00", 120),
    )
    for from_time, to_date, end_time, expected in cases:
        from_date = date(2027, 1, 4) if from_time == "16:00" else date(2027, 1, 5)
        result = calculate_range(from_date, from_time, to_date, end_time, periods)
        assert result["total_minutes"] == expected
    friday_monday = calculate_range(date(2027, 1, 8), "08:00", date(2027, 1, 11), "17:00", periods)
    assert friday_monday["total_minutes"] == 960
    period.holidays = [{"date": "2027-01-11", "name": "Office closed"}]
    period.save(update_fields=["holidays"])
    holiday = calculate_range(date(2027, 1, 8), "08:00", date(2027, 1, 11), "17:00", {2027: period})
    assert holiday["total_minutes"] == 480
    with pytest.raises(ValidationError):
        calculate_range(date(2027, 1, 5), "12:00", date(2027, 1, 5), "13:00", periods)


def test_period_backfill_preserves_grants_and_uses_workspace_year(workspace, create_user, mocker):
    migration = import_module("plane.db.migrations.0130_annual_leave_period_defaults")
    workspace.timezone = "Asia/Ho_Chi_Minh"
    workspace.save(update_fields=["timezone"])
    for year in (2026, 2027, 2028):
        AnnualLeavePeriod.objects.create(workspace=workspace, year=year, default_day_minutes=480, timezone_name="UTC")
    _, member = make_employee(workspace, "existing@plane.so")
    period = AnnualLeavePeriod.objects.get(workspace=workspace, year=2026)
    balance = AnnualLeaveService.grant(workspace, member, create_user, period, 5760)
    mocker.patch.object(migration.timezone, "now", return_value=datetime(2026, 12, 31, 18, tzinfo=UTC))
    migration.populate_periods(apps, connection.schema_editor())
    periods = AnnualLeavePeriod.objects.filter(workspace=workspace)
    assert periods.get(is_default=True).year == 2027
    assert periods.get(id=period.id).name == "Annual Leave 2026"
    assert remaining(balance) == 5760


def test_event_backfill_preserves_legacy_deductions_and_allows_refund(workspace, create_user):
    migration = import_module("plane.db.migrations.0131_annual_leave_request_events")
    employee, member = make_employee(workspace, "legacy@plane.so")
    period = make_period(workspace, 2027, create_user)
    balance = AnnualLeaveService.grant(workspace, member, create_user, period, 960)
    request = AnnualLeaveRequest.objects.create(employee=member, status="approved", decided_by=create_user)
    request.days.create(balance=balance, local_date="2027-01-05", unit="full_day", minutes=480)
    request.entries.create(balance=balance, entry_type="deduction", actor=create_user, minutes_delta=-480)
    migration.populate_events(apps, connection.schema_editor())
    assert remaining(balance) == 480
    assert request.events.get(to_status="pending").actor == employee
    decision = request.events.get(to_status="approved")
    assert decision.actor == create_user
    assert decision.entries.get().minutes_delta == -480
    AnnualLeaveService.cancel(request.id, create_user, "Rescheduled")
    assert request.events.get(to_status="cancelled").entries.get().minutes_delta == 480
    assert remaining(balance) == 960


def test_annual_leave_grant_approve_and_refund(workspace, create_user):
    employee, member = make_employee(workspace, "annual-leave-employee@plane.so")
    period = make_period(workspace, 2027, create_user)
    balance = AnnualLeaveService.grant(workspace, member, create_user, period, 5760, "Annual allowance")
    request = AnnualLeaveService.create_request(
        workspace, member, employee, [{"date": "2027-01-05", "unit": "hours", "minutes": 480}], reason="Trip"
    )
    assert remaining(balance) == 12 * 480
    AnnualLeaveService.approve(request.id, create_user)
    assert remaining(balance) == 11 * 480
    second = AnnualLeaveService.create_request(
        workspace, member, employee, [{"date": "2027-01-06", "unit": "hours", "minutes": 120}], reason="Trip"
    )
    AnnualLeaveService.approve(second.id, create_user)
    assert remaining(balance) == 10.75 * 480
    AnnualLeaveService.cancel(second.id, create_user, "Plans changed")
    assert remaining(balance) == 11 * 480
    assert AnnualLeaveRequest.objects.get(pk=second.id).status == AnnualLeaveRequest.Status.CANCELLED


def test_annual_leave_request_is_split_by_calendar_year(workspace, create_user):
    employee, member = make_employee(workspace, "annual-leave-cross-year@plane.so")
    period_2026 = make_period(workspace, 2026, create_user)
    period_2027 = make_period(workspace, 2027, create_user)
    current = AnnualLeaveService.grant(workspace, member, create_user, period_2026, 480, "2026 allowance")
    next_year = AnnualLeaveService.grant(workspace, member, create_user, period_2027, 480, "2027 allowance")
    request = AnnualLeaveService.create_request(
        workspace,
        member,
        employee,
        [{"date": "2026-12-31", "unit": "full_day"}, {"date": "2027-01-01", "unit": "full_day"}],
        reason="Trip",
    )
    AnnualLeaveService.approve(request.id, create_user)
    assert remaining(current) == remaining(next_year) == 0
    AnnualLeaveService.cancel(request.id, create_user, "Plans changed")
    assert remaining(current) == remaining(next_year) == 480


def test_annual_leave_cancel_refunds_multi_day_request_once(workspace, create_user):
    employee, member = make_employee(workspace, "annual-leave-multi-day@plane.so")
    period = make_period(workspace, 2027, create_user)
    balance = AnnualLeaveService.grant(workspace, member, create_user, period, 960, "Annual allowance")
    request = AnnualLeaveService.create_request(
        workspace,
        member,
        employee,
        [
            {"date": "2027-01-05", "unit": "hours", "minutes": 480},
            {"date": "2027-01-06", "unit": "hours", "minutes": 480},
        ],
        reason="Trip",
    )
    AnnualLeaveService.approve(request.id, create_user)
    AnnualLeaveService.cancel(request.id, create_user, "Plans changed")
    with pytest.raises(AnnualLeaveConflict):
        AnnualLeaveService.cancel(request.id, create_user, "Plans changed")
    assert remaining(balance) == 960
    assert request.entries.filter(entry_type=AnnualLeaveLedgerEntry.Kind.REFUND).count() == 1


def test_annual_leave_approve_retry_does_not_double_deduct(workspace, create_user):
    employee, member = make_employee(workspace, "annual-leave-retry@plane.so")
    period = make_period(workspace, 2027, create_user)
    AnnualLeaveService.grant(workspace, member, create_user, period, 480, "Annual allowance")
    request = AnnualLeaveService.create_request(
        workspace, member, employee, [{"date": "2027-01-05", "unit": "full_day"}], reason="Trip"
    )
    AnnualLeaveService.approve(request.id, create_user)
    with pytest.raises(AnnualLeaveConflict):
        AnnualLeaveService.approve(request.id, create_user)
    assert request.entries.filter(entry_type=AnnualLeaveLedgerEntry.Kind.DEDUCTION).count() == 1


def test_approval_checks_total_approved_minutes_per_date(workspace, create_user):
    employee, member = make_employee(workspace, "partial@plane.so")
    period = make_period(workspace, 2027, create_user)
    balance = AnnualLeaveService.grant(workspace, member, create_user, period, 960)
    requests = [
        AnnualLeaveService.create_request(
            workspace, member, employee, [{"date": "2027-02-01", "unit": "hours", "minutes": minutes}], reason="Trip"
        )
        for minutes in (120, 360, 30)
    ]
    AnnualLeaveService.approve(requests[0].id, create_user)
    AnnualLeaveService.approve(requests[1].id, create_user)
    with pytest.raises(ValidationError):
        AnnualLeaveService.approve(requests[2].id, create_user)
    assert remaining(balance) == 480
    assert not requests[2].entries.exists()


def test_insufficient_funds_in_one_year_prevents_all_deductions(workspace, create_user):
    employee, member = make_employee(workspace, "cross-year@plane.so")
    for year, minutes in [(2026, 480), (2027, 480)]:
        AnnualLeaveService.grant(workspace, member, create_user, make_period(workspace, year, create_user), minutes)
    request = AnnualLeaveService.create_request(
        workspace,
        member,
        employee,
        [{"date": "2026-12-31", "unit": "full_day"}, {"date": "2027-01-01", "unit": "full_day"}],
        reason="Trip",
    )
    period = AnnualLeavePeriod.objects.get(workspace=workspace, year=2027)
    AnnualLeaveService.grant(workspace, member, create_user, period, -240, "Correction", adjustment=True)
    with pytest.raises(ValidationError):
        AnnualLeaveService.approve(request.id, create_user)
    request.refresh_from_db()
    assert request.status == AnnualLeaveRequest.Status.PENDING
    assert not request.entries.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("same_request", [True, False], ids=["same-request", "competing-for-last-day"])
def test_concurrent_admin_and_lead_approval_posts_exactly_once(workspace, create_user, same_request):
    employee, member = make_employee(workspace, "concurrent@plane.so")
    lead, manager = make_employee(workspace, "lead@plane.so")
    AnnualLeaveManagerAssignment.objects.create(manager=manager, employee=member)
    period = make_period(workspace, 2027, create_user)
    grant = 960 if same_request else 480
    balance = AnnualLeaveService.grant(workspace, member, create_user, period, grant)
    request = AnnualLeaveService.create_request(
        workspace, member, employee, [{"date": "2027-02-01", "unit": "full_day"}], reason="Trip"
    )
    second = (
        request
        if same_request
        else AnnualLeaveService.create_request(
            workspace, member, employee, [{"date": "2027-02-02", "unit": "full_day"}], reason="Trip"
        )
    )
    ready = Barrier(2, timeout=10)

    def approve(request_id, actor):
        try:
            connections["default"].ensure_connection()
            ready.wait()
            AnnualLeaveService.approve(request_id, actor)
            return "approved"
        except AnnualLeaveConflict:
            return "conflict"
        except ValidationError:
            return "validation"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(approve, [request.id, second.id], [lead, create_user]))
    assert results == ["approved", "conflict" if same_request else "validation"]
    approved = member.leave_requests.get(status=AnnualLeaveRequest.Status.APPROVED)
    deduction = balance.entries.get(entry_type=AnnualLeaveLedgerEntry.Kind.DEDUCTION)
    assert deduction.request == approved
    assert deduction.actor_id == approved.decided_by_id
    assert remaining(balance) == grant - 480


@pytest.mark.django_db(transaction=True)
def test_concurrent_status_changes_refund_only_once(workspace, create_user):
    employee, member = make_employee(workspace, "refund@plane.so")
    period = make_period(workspace, 2027, create_user)
    balance = AnnualLeaveService.grant(workspace, member, create_user, period, 480)
    request = AnnualLeaveService.create_request(
        workspace, member, employee, [{"date": "2027-01-05", "unit": "full_day"}], reason="Trip"
    )
    approved = AnnualLeaveService.approve(request.id, create_user)
    ready = Barrier(2, timeout=10)

    def correct(target):
        try:
            connections["default"].ensure_connection()
            ready.wait()
            AnnualLeaveService.change_status(request.id, create_user, target, "Correction", approved.updated_at)
            return True
        except AnnualLeaveConflict:
            return False
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(correct, ["pending", "rejected"])) == 1
    assert remaining(balance) == 480
    assert request.entries.filter(entry_type=AnnualLeaveLedgerEntry.Kind.REFUND).count() == 1
    assert request.events.count() == 3
