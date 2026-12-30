# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.
# ruff: noqa: E501

from uuid import uuid4

import pytest
from django.db.models import Sum

from plane.app.services.annual_leave import AnnualLeaveConflict, AnnualLeaveService
from plane.db.models import AnnualLeaveLedgerEntry, AnnualLeavePeriod, AnnualLeaveRequest, User, WorkspaceMember


def make_employee(workspace, email):
    user = User.objects.create(
        email=email, username=f"annual_leave_{uuid4().hex}", first_name="Leave", last_name="Employee"
    )
    return user, WorkspaceMember.objects.create(workspace=workspace, member=user, role=15)


def make_period(workspace, year, admin):
    return AnnualLeavePeriod.objects.create(
        workspace=workspace, year=year, default_day_minutes=480, timezone_name="UTC", created_by=admin
    )


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
def test_annual_leave_grant_approve_and_refund(workspace, create_user):
    employee, member = make_employee(workspace, "annual-leave-employee@plane.so")
    period = make_period(workspace, 2027, create_user)
    AnnualLeaveService.grant(workspace, member, create_user, period, 5760, "Annual allowance")
    request = AnnualLeaveService.create_request(
        workspace, member, employee, [{"date": "2027-01-05", "unit": "hours", "minutes": 480}]
    )
    AnnualLeaveService.approve(request.id, create_user)
    assert AnnualLeaveService._used(member.leave_balances.get(period=period).id) == 11 * 480
    second = AnnualLeaveService.create_request(
        workspace, member, employee, [{"date": "2027-01-06", "unit": "hours", "minutes": 120}]
    )
    AnnualLeaveService.approve(second.id, create_user)
    assert AnnualLeaveService._used(member.leave_balances.get(period=period).id) == 10.75 * 480
    AnnualLeaveService.cancel(second.id, employee, "Plans changed")
    assert AnnualLeaveService._used(member.leave_balances.get(period=period).id) == 11 * 480
    assert AnnualLeaveRequest.objects.get(pk=second.id).status == AnnualLeaveRequest.Status.CANCELLED


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
def test_annual_leave_request_is_split_by_calendar_year(workspace, create_user):
    employee, member = make_employee(workspace, "annual-leave-cross-year@plane.so")
    period_2026 = make_period(workspace, 2026, create_user)
    period_2027 = make_period(workspace, 2027, create_user)
    AnnualLeaveService.grant(workspace, member, create_user, period_2026, 480, "2026 allowance")
    AnnualLeaveService.grant(workspace, member, create_user, period_2027, 480, "2027 allowance")
    request = AnnualLeaveService.create_request(
        workspace,
        member,
        employee,
        [{"date": "2026-12-31", "unit": "full_day"}, {"date": "2027-01-01", "unit": "full_day"}],
    )
    AnnualLeaveService.approve(request.id, create_user)
    totals = {
        row["balance__period_id"]: row["total"]
        for row in AnnualLeaveLedgerEntry.objects.filter(balance__employee=member)
        .values("balance__period_id")
        .annotate(total=Sum("minutes_delta"))
    }
    assert totals[period_2026.id] == 0
    assert totals[period_2027.id] == 0


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
def test_annual_leave_cancel_refunds_multi_day_request_once(workspace, create_user):
    employee, member = make_employee(workspace, "annual-leave-multi-day@plane.so")
    period = make_period(workspace, 2027, create_user)
    AnnualLeaveService.grant(workspace, member, create_user, period, 960, "Annual allowance")
    request = AnnualLeaveService.create_request(
        workspace,
        member,
        employee,
        [
            {"date": "2027-01-05", "unit": "hours", "minutes": 480},
            {"date": "2027-01-06", "unit": "hours", "minutes": 480},
        ],
    )
    AnnualLeaveService.approve(request.id, create_user)
    AnnualLeaveService.cancel(request.id, employee, "Plans changed")
    assert AnnualLeaveService._used(member.leave_balances.get(period=period).id) == 960
    assert AnnualLeaveLedgerEntry.objects.filter(
        request=request, entry_type=AnnualLeaveLedgerEntry.Kind.REFUND
    ).count() == 1


@pytest.mark.unit
@pytest.mark.django_db(transaction=True)
def test_annual_leave_approve_retry_does_not_double_deduct(workspace, create_user):
    employee, member = make_employee(workspace, "annual-leave-retry@plane.so")
    period = make_period(workspace, 2027, create_user)
    AnnualLeaveService.grant(workspace, member, create_user, period, 480, "Annual allowance")
    request = AnnualLeaveService.create_request(
        workspace, member, employee, [{"date": "2027-01-05", "unit": "full_day"}]
    )
    AnnualLeaveService.approve(request.id, create_user)
    with pytest.raises(AnnualLeaveConflict):
        AnnualLeaveService.approve(request.id, create_user)
    assert AnnualLeaveLedgerEntry.objects.filter(
        request=request, entry_type=AnnualLeaveLedgerEntry.Kind.DEDUCTION
    ).count() == 1
