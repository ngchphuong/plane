# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from plane.db.models import AnnualLeavePeriod, AnnualLeaveRequest, AnnualLeaveRequestDay, Notification, WorkspaceMember
from plane.tests.factories import WorkspaceFactory, WorkspaceMemberFactory

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


def client_for(member):
    client = APIClient()
    client.force_authenticate(user=member.member)
    return client


def post(client, url, **data):
    response = client.post(url, data, format="json")
    assert response.status_code in (200, 201), response.content
    return response.json()


@pytest.fixture
def base(workspace):
    return f"/api/workspaces/{workspace.slug}/annual-leave"


@pytest.fixture
def period(base, session_client):
    return post(
        session_client, f"{base}/periods/", year=2027, name="Team holidays", default_day_hours=8, is_default=False
    )


@pytest.fixture
def employee(workspace):
    return WorkspaceMemberFactory(workspace=workspace, role=15)


def test_period_default_and_rename_are_workspace_scoped(session_client, base, period, workspace):
    assert period["is_default"] is True
    assert period["default_day_minutes"] == 480
    assert {key: period[key] for key in ("work_start", "lunch_start", "lunch_end", "work_end")} == {
        "work_start": "08:00",
        "lunch_start": "12:00",
        "lunch_end": "13:00",
        "work_end": "17:00",
    }
    other = AnnualLeavePeriod.objects.create(
        workspace=WorkspaceFactory(owner=workspace.owner),
        name="Other",
        year=2027,
        default_day_minutes=480,
        timezone_name="UTC",
        is_default=True,
    )
    periods_url = f"{base}/periods/"
    upcoming = {"name": "2028", "year": 2028, "default_day_hours": 7.5, "is_default": False}
    second = post(session_client, periods_url, **upcoming)
    assert not second["is_default"]
    assert session_client.post(periods_url, upcoming, format="json").status_code in (400, 409)
    update = {"name": "Annual Leave 2028", "is_default": True}
    response = session_client.patch(f"{periods_url}{second['id']}/", update, format="json")
    assert response.status_code == 200
    assert response.json()["name"] == update["name"]
    assert response.json()["default_day_minutes"] == 450
    assert {row["year"]: row["is_default"] for row in session_client.get(periods_url).json()} == {
        2027: False,
        2028: True,
    }
    other.refresh_from_db()
    assert other.is_default


def test_period_working_hours_validation_and_day_minutes(session_client, base, period):
    detail = f"{base}/periods/{period['id']}/"
    custom = {"work_start": "09:00", "lunch_start": "12:30", "lunch_end": "13:30", "work_end": "18:00"}
    response = session_client.patch(detail, custom, format="json")
    assert response.status_code == 200, response.content
    assert {key: response.json()[key] for key in custom} == custom
    assert response.json()["default_day_minutes"] == 480
    invalid = (
        {"work_start": "12:00", "lunch_start": "08:00", "lunch_end": "13:00", "work_end": "17:00"},
        {"work_start": "08:00", "lunch_start": "12:00", "lunch_end": "12:00", "work_end": "17:00"},
        {"work_start": "08:00", "lunch_start": "12:00", "lunch_end": "13:00", "work_end": "07:00"},
        {"work_start": "8:00", "lunch_start": "12:00", "lunch_end": "13:00", "work_end": "17:00"},
    )
    for edit in invalid:
        assert session_client.patch(detail, edit, format="json").status_code == 400
    assert AnnualLeavePeriod.objects.get(pk=period["id"]).default_day_minutes == 480


def test_invalid_period_edits_preserve_the_default(session_client, base, period):
    detail = f"{base}/periods/{period['id']}/"
    for edit in ({"year": 2028}, {"name": "  "}, {"is_default": False}, {"default_day_hours": 7.75}):
        assert session_client.patch(detail, edit, format="json").status_code == 400
    assert session_client.get(f"{base}/periods/").json() == [period]


def test_time_preview_and_request_snapshot_are_immutable(session_client, base, period, employee):
    post(session_client, f"{base}/balances/grant/", employee_id=str(employee.id), year=2027, days=12)
    client = client_for(employee)
    preview_url = f"{base}/requests/preview/"

    def preview(from_date, from_time, to_date, to_time):
        response = client.post(
            preview_url,
            {
                "from_date": from_date,
                "from_time": from_time,
                "to_date": to_date,
                "to_time": to_time,
                "reason": "Trip",
            },
            format="json",
        )
        assert response.status_code == 200, response.content
        return response.json()

    assert preview("2027-01-05", "08:00", "2027-01-05", "09:15")["total_minutes"] == 75
    assert preview("2027-01-05", "11:30", "2027-01-05", "13:30")["total_minutes"] == 60
    assert preview("2027-01-05", "08:00", "2027-01-05", "17:00")["total_minutes"] == 480
    assert preview("2027-01-04", "16:00", "2027-01-05", "09:00")["total_minutes"] == 120
    assert preview("2027-01-08", "08:00", "2027-01-11", "17:00")["total_minutes"] == 960
    assert (
        client.post(
            preview_url,
            {
                "from_date": "2027-01-05",
                "from_time": "12:00",
                "to_date": "2027-01-05",
                "to_time": "13:00",
                "reason": "Lunch only",
            },
            format="json",
        ).status_code
        == 400
    )

    payload = {
        "from_date": "2027-01-05",
        "from_time": "08:00",
        "to_date": "2027-01-05",
        "to_time": "09:15",
        "reason": "Trip",
    }
    created = post(client, f"{base}/requests/", **payload)
    request = AnnualLeaveRequest.objects.get(pk=created["id"])
    assert (request.from_date.isoformat(), request.from_time, request.to_date.isoformat(), request.to_time) == (
        "2027-01-05",
        "08:00",
        "2027-01-05",
        "09:15",
    )
    assert request.working_hours_snapshot == {
        "2027": {
            "work_start": "08:00",
            "lunch_start": "12:00",
            "lunch_end": "13:00",
            "work_end": "17:00",
        }
    }
    [day] = list(request.days.all())
    assert day.minutes == 75
    assert day.segments == [{"date": "2027-01-05", "start_minute": 480, "end_minute": 555, "minutes": 75}]

    detail = f"{base}/requests/{created['id']}/"
    edited = payload | {
        "from_time": "08:00",
        "to_time": "10:00",
        "reason": "Rescheduled",
        "updated_at": created["updated_at"],
    }
    response = client.patch(detail, edited, format="json")
    assert response.status_code == 200, response.content
    request.refresh_from_db()
    assert request.to_time == "10:00"
    assert request.reason == "Rescheduled"
    [active] = list(request.days.all())
    assert active.minutes == 120
    assert active.segments == [{"date": "2027-01-05", "start_minute": 480, "end_minute": 600, "minutes": 120}]
    assert AnnualLeaveRequestDay.all_objects.filter(request=request, deleted_at__isnull=False).exists()
    assert client.patch(detail, edited, format="json").status_code == 409
    changed = session_client.patch(
        f"{base}/periods/{period['id']}/",
        {"work_start": "09:00"},
        format="json",
    )
    assert changed.status_code == 200, changed.content
    request.refresh_from_db()
    active.refresh_from_db()
    assert request.working_hours_snapshot["2027"]["work_start"] == "08:00"
    assert active.minutes == 120
    assert active.segments == [{"date": "2027-01-05", "start_minute": 480, "end_minute": 600, "minutes": 120}]


def test_time_range_skips_weekends_and_holidays(session_client, base, period, employee):
    post(session_client, f"{base}/balances/grant/", employee_id=str(employee.id), year=2027, days=4)
    changed = session_client.patch(
        f"{base}/periods/{period['id']}/",
        {"holidays": [{"date": "2027-01-12", "name": "Office closed"}]},
        format="json",
    )
    assert changed.status_code == 200, changed.content
    client = client_for(employee)
    payload = {
        "from_date": "2027-01-08",
        "from_time": "08:00",
        "to_date": "2027-01-12",
        "to_time": "17:00",
        "reason": "Trip",
    }
    preview = post(client, f"{base}/requests/preview/", **payload)
    assert preview["total_minutes"] == 960
    assert [day.get("local_date", day.get("date")) for day in preview["days"]] == ["2027-01-08", "2027-01-11"]
    request = post(client, f"{base}/requests/", **payload)
    assert [day["local_date"] for day in request["days"]] == ["2027-01-08", "2027-01-11"]
    assert request["total_minutes"] == 960


def test_time_overlap_is_half_open_and_admin_actions_need_no_reason(session_client, base, period, employee):
    post(session_client, f"{base}/balances/grant/", employee_id=str(employee.id), year=2027, days=4)
    client = client_for(employee)

    def submit(from_time, to_time, day="2027-01-14"):
        return post(
            client,
            f"{base}/requests/",
            from_date=day,
            from_time=from_time,
            to_date=day,
            to_time=to_time,
            reason="Trip",
        )

    first = submit("08:00", "09:00")
    adjacent = submit("09:00", "10:00")
    overlap = submit("08:59", "09:01")
    first_approved = post(session_client, f"{base}/requests/{first['id']}/approve/", updated_at=first["updated_at"])
    adjacent_approved = post(
        session_client, f"{base}/requests/{adjacent['id']}/approve/", updated_at=adjacent["updated_at"]
    )
    assert first_approved["status"] == adjacent_approved["status"] == "approved"
    response = session_client.post(
        f"{base}/requests/{overlap['id']}/approve/",
        {"updated_at": overlap["updated_at"]},
        format="json",
    )
    assert response.status_code == 400, response.content

    cancel = session_client.post(
        f"{base}/requests/{first['id']}/cancel/", {"updated_at": first_approved["updated_at"]}, format="json"
    )
    assert cancel.status_code == 200, cancel.content
    assert cancel.json()["status"] == "cancelled"
    rejected = submit("10:00", "11:00", day="2027-01-15")
    response = session_client.post(
        f"{base}/requests/{rejected['id']}/reject/", {"updated_at": rejected["updated_at"]}, format="json"
    )
    assert response.status_code == 200, response.content


def test_lead_rejection_requires_reason(session_client, base, period, employee):
    manager = WorkspaceMemberFactory(workspace=employee.workspace, role=15)
    post(
        session_client,
        f"{base}/manager-assignments/",
        manager_id=str(manager.id),
        employee_id=str(employee.id),
    )
    post(session_client, f"{base}/balances/grant/", employee_id=str(employee.id), year=2027, days=2)
    client = client_for(employee)
    request = post(
        client,
        f"{base}/requests/",
        from_date="2027-01-18",
        from_time="08:00",
        to_date="2027-01-18",
        to_time="09:00",
        reason="Trip",
    )
    lead = client_for(manager)
    detail = f"{base}/requests/{request['id']}/reject/"
    assert lead.post(detail, {"updated_at": request["updated_at"]}, format="json").status_code == 400
    response = lead.post(
        detail,
        {"updated_at": request["updated_at"], "reason": "Coverage"},
        format="json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "rejected"


def test_grant_snapshot_drives_adjustment_preview_and_pending_totals(session_client, base, period, employee, workspace):
    change = {"employee_id": str(employee.id), "year": 2027, "days": 12}
    grant = post(session_client, f"{base}/balances/grant/", **change)
    assert grant["remaining_minutes"] == 5760
    update = session_client.patch(f"{base}/periods/{period['id']}/", {"default_day_hours": 6}, format="json")
    assert update.status_code == 200
    later = WorkspaceMemberFactory(workspace=workspace, role=15)
    new_grant = post(session_client, f"{base}/balances/grant/", employee_id=str(later.id), year=2027, days=1)
    assert new_grant["remaining_minutes"] == 360

    change.update(days=-0.5, reason="Correction", idempotency_key=str(uuid4()))
    adjustments = f"{base}/balances/adjust/"
    for edit in ({"reason": ""}, {"days": -13}, {"days": 0.001}):
        assert session_client.post(adjustments, change | edit, format="json").status_code == 400
    for _ in range(2):
        result = post(session_client, adjustments, **change)
        assert result["remaining_minutes"] == 5520
    client = client_for(employee)
    days = [
        {"date": "2027-01-05", "unit": "full_day"},
        {"date": "2027-01-06", "unit": "half_day"},
        {"date": "2027-01-07", "unit": "hours", "hours": 2.5},
    ]
    for invalid in ([days[0], days[0]], [days[-1] | {"hours": 0}], [days[-1] | {"hours": 9}]):
        assert client.post(f"{base}/requests/", {"days": invalid, "reason": "Trip"}, format="json").status_code == 400
    preview = post(client, f"{base}/requests/preview/", days=days)
    assert [day["minutes"] for day in preview["days"]] == [480, 240, 150]
    [breakdown] = preview["breakdown_by_year"]
    assert breakdown["year"] == 2027
    assert breakdown["minutes"] == 870
    assert breakdown["day_minutes_snapshot"] == 480
    assert breakdown["remaining_minutes"] == 5520
    assert breakdown["after_minutes"] == 4650
    request = post(client, f"{base}/requests/", days=days, reason="Trip")
    assert request["status"] == "pending"
    assert request["total_minutes"] == preview["total_minutes"] == 870
    overview = client.get(f"{base}/overview/?year=2027").json()
    assert overview["period"]["id"] == period["id"]
    assert overview["day_minutes_snapshot"] == 480
    assert overview["pending_minutes"] == 870
    assert overview["remaining_minutes"] == 5520
    assert overview["used_minutes"] == 0


def test_cross_year_preview_and_pending_use_each_granted_conversion(session_client, base, period, employee):
    post(session_client, f"{base}/periods/", year=2028, name="2028", default_day_hours=7.5, is_default=True)
    days = [{"date": "2027-12-31", "unit": "full_day"}, {"date": "2028-01-03", "unit": "half_day"}]
    client = client_for(employee)
    requests = f"{base}/requests/"
    post(session_client, f"{base}/balances/grant/", employee_id=str(employee.id), year=2027, days=1)
    assert client.post(requests, {"days": days, "reason": "Trip"}, format="json").status_code == 400
    assert client.get(f"{requests}?year=2027").json() == []
    post(session_client, f"{base}/balances/grant/", employee_id=str(employee.id), year=2028, days=1)
    span = {"date": "2027-01-01", "end_date": "2028-01-01", "unit": "full_day"}
    assert post(client, f"{requests}preview/", days=[span])["total_minutes"] == 261 * 480
    too_long = {"days": [span | {"end_date": "2028-01-02"}]}
    assert client.post(f"{requests}preview/", too_long, format="json").status_code == 400
    preview = post(client, f"{requests}preview/", days=days)
    assert {row["year"]: row["minutes"] for row in preview["breakdown_by_year"]} == {2027: 480, 2028: 225}
    request = post(client, requests, days=days, reason="Trip")
    assert request["total_minutes"] == 705
    assert session_client.get(f"{base}/pending-count/").json() == {"count": 1}
    for year, pending in [(2027, 480), (2028, 225)]:
        assert client.get(f"{base}/overview/?year={year}").json()["pending_minutes"] == pending
        assert [r["id"] for r in client.get(f"{requests}?year={year}").json()] == [request["id"]]


@pytest.mark.parametrize(("role", "active"), [(5, True), (20, False)])
def test_guest_or_inactive_admin_has_no_access(base, workspace, role, active):
    client = client_for(WorkspaceMemberFactory(workspace=workspace, role=role, is_active=active))
    assert client.get(f"{base}/periods/").status_code == 403
    assert client.get(f"{base}/requests/?year=2027").status_code == 403
    assert client.get(f"{base}/pending-count/").status_code == 403
    assert client.get(f"{base}/ledger/?year=2027").status_code == 403


def test_admin_history_and_ledger_stay_personal(session_client, base, period, employee, workspace):
    admin = WorkspaceMember.objects.get(workspace=workspace, member=workspace.owner)
    days = [{"date": "2027-02-01", "unit": "full_day"}]
    for person in (admin, employee):
        post(session_client, f"{base}/balances/grant/", employee_id=str(person.pk), year=2027, days=2)
    mine = post(session_client, f"{base}/requests/", days=days, reason="Trip")
    client = client_for(employee)
    team = post(client, f"{base}/requests/", days=days, reason="Trip")
    assert session_client.post(f"{base}/requests/{mine['id']}/approve/").status_code == 403
    change = {"status": "approved", "updated_at": mine["updated_at"], "reason": "Confirmed"}
    assert session_client.post(f"{base}/requests/{mine['id']}/status/", change, format="json").status_code == 403
    assert session_client.get(f"{base}/pending-count/").json() == {"count": 1}
    approvals = f"{base}/requests/?year=2027&scope=approvals"
    assert [r["id"] for r in session_client.get(approvals).json()] == [team["id"]]
    assert client.get(approvals).status_code == 403
    post(session_client, f"{base}/requests/{team['id']}/approve/")
    assert session_client.get(approvals).json() == []
    history = f"{base}/requests/?year=2027"
    assert [r["id"] for r in session_client.get(history).json()] == [mine["id"]]
    assert session_client.get(f"{base}/requests/?year=2026").json() == []
    [approved] = client.get(history).json()
    assert approved["decided_by"]["id"] == str(admin.member_id)
    assert approved["employee"]["id"] == str(employee.member_id)
    assert approved["status"] == "approved"
    assert approved["created_at"]
    ledger = f"{base}/ledger/?year=2027"
    [own_entry] = session_client.get(ledger).json()
    assert own_entry["entry_type"] == "grant"
    deduction, grant = client.get(ledger).json()
    assert deduction["request"] == team["id"]
    assert deduction["actor"]["id"] == str(admin.member_id)
    assert deduction["minutes_delta"] == -480
    assert grant["minutes_delta"] == 960


def test_lead_can_grant_and_review_only_assigned_people(session_client, base, period, employee, workspace, mock_celery):
    manager = WorkspaceMemberFactory(workspace=workspace, role=15)
    lead = client_for(manager)
    assignments = f"{base}/manager-assignments/"
    link = {"manager_id": str(manager.pk), "employee_id": str(employee.pk)}
    assert lead.post(assignments, link, format="json").status_code == 403
    assignment = post(session_client, assignments, **link)
    assert lead.post(f"{base}/periods/", {"year": 2028, "name": "2028", "default_day_hours": 8}).status_code == 403
    assert lead.patch(f"{base}/periods/{period['id']}/", {"name": "Other"}, format="json").status_code == 403

    other = WorkspaceMemberFactory(workspace=workspace, role=15)
    unassigned = {"employee_id": str(other.pk), "year": 2027, "days": 1}
    grants = f"{base}/balances/grant/"
    assert lead.post(grants, unassigned, format="json").status_code == 403
    post(session_client, grants, **unassigned)
    post(lead, grants, employee_id=str(employee.pk), year=2027, days=2)
    balances = lead.get(f"{base}/balances/?year=2027").json()
    assert [b["employee"]["id"] for b in balances] == [str(employee.member_id)]

    days = [{"date": "2027-01-05", "unit": "half_day"}]
    assigned = post(client_for(employee), f"{base}/requests/", days=days, reason="Trip")
    unrelated = post(client_for(other), f"{base}/requests/", days=days, reason="Trip")
    queue = lead.get(f"{base}/requests/?scope=approvals&year=2027").json()
    assert [r["id"] for r in queue] == [assigned["id"]]
    count_url = f"{base}/pending-count/"
    assert session_client.get(count_url).json() == {"count": 2}
    assert lead.get(count_url).json() == {"count": 1}
    assert client_for(employee).get(count_url).json() == {"count": 0}
    assert lead.get(f"{base}/requests/?year=2027").json() == []
    assert lead.get(f"{base}/ledger/?year=2027").json() == []
    assert lead.post(f"{base}/requests/{unrelated['id']}/approve/").status_code in (403, 404)
    assert lead.get(f"{base}/requests/{unrelated['id']}/").status_code in (403, 404)
    change = {"status": "cancelled", "updated_at": assigned["updated_at"], "reason": "Correction"}
    for action in ("cancel", "status"):
        assert lead.post(f"{base}/requests/{assigned['id']}/{action}/", change, format="json").status_code == 403
    rejected = post(lead, f"{base}/requests/{assigned['id']}/reject/", reason="Coverage")
    assert rejected["status"] == "rejected"
    post(session_client, f"{base}/requests/{unrelated['id']}/approve/")
    history = f"{base}/requests/?scope=history&year=2027"
    assert [r["id"] for r in lead.get(history).json()] == [assigned["id"]]
    assert lead.get(count_url).json() == {"count": 0}
    assert client_for(employee).get(f"{base}/overview/?year=2027").json()["remaining_minutes"] == 960

    assert session_client.delete(f"{assignments}{assignment['id']}/").status_code == 204
    assert lead.get(f"{base}/requests/?scope=approvals&year=2027").status_code == 403
    assert lead.get(history).status_code == 403


def test_request_actions_cannot_cross_workspaces_even_for_shared_admin(
    session_client, base, period, employee, workspace
):
    post(session_client, f"{base}/balances/grant/", employee_id=str(employee.id), year=2027, days=1)
    days = [{"date": "2027-03-01", "unit": "full_day"}]
    request = post(client_for(employee), f"{base}/requests/", days=days, reason="Trip")
    other = WorkspaceFactory(owner=workspace.owner)
    WorkspaceMemberFactory(workspace=other, member=workspace.owner, role=20)
    requests = f"/api/workspaces/{other.slug}/annual-leave/requests/"
    assert session_client.get(f"{requests}?year=2027&scope=approvals").json() == []
    detail = f"{requests}{request['id']}/"
    assert session_client.get(detail).status_code in (403, 404)
    payload = {"reason": "Changed plans", "updated_at": request["updated_at"]}
    assert session_client.patch(detail, payload | {"days": days}, format="json").status_code in (403, 404)
    for action in ("approve", "reject", "cancel", "status"):
        data = payload | {"status": "approved"} if action == "status" else payload
        assert session_client.post(f"{detail}{action}/", data, format="json").status_code in (403, 404)
    assert client_for(employee).get(f"{base}/requests/{request['id']}/").json()["status"] == "pending"


@pytest.fixture
def funded(session_client, base, period, employee):
    post(session_client, f"{base}/balances/grant/", employee_id=str(employee.pk), year=2027, days=12)
    return client_for(employee)


@pytest.fixture
def pending(funded, base):
    return post(funded, f"{base}/requests/", days=[{"date": "2027-01-05", "unit": "full_day"}], reason="Trip")


def test_admin_status_cycles_balance_and_audit_each_transition_once(session_client, base, funded, pending, workspace):
    detail = f"{base}/requests/{pending['id']}/"
    status_url = f"{detail}status/"
    overview = f"{base}/overview/?year=2027"
    assert funded.get(overview).json()["remaining_minutes"] == 96 * 60
    initial = {"status": "approved", "updated_at": pending["updated_at"], "reason": "Confirmed"}
    for invalid in ({"reason": " "}, {"updated_at": None}, {"status": "unknown"}):
        assert session_client.post(status_url, initial | invalid, format="json").status_code == 400
    assert funded.post(status_url, initial, format="json").status_code == 403
    current = pending
    changes = [
        ("approved", 88),
        ("rejected", 96),
        ("approved", 88),
        ("pending", 96),
        ("approved", 88),
        ("cancelled", 96),
    ]
    for target, hours in changes:
        payload = {"status": target, "updated_at": current["updated_at"], "reason": f"Correction to {target}"}
        current = post(session_client, status_url, **payload)
        assert current["status"] == target
        assert session_client.post(status_url, payload, format="json").status_code == 409
        if target == "rejected":
            assert session_client.post(status_url, initial, format="json").status_code == 409
        assert funded.get(overview).json()["remaining_minutes"] == hours * 60
    reopen = initial | {"updated_at": current["updated_at"]}
    assert session_client.post(status_url, reopen, format="json").status_code in (400, 409)
    timeline = funded.get(detail).json()["timeline"]
    assert sorted(event["to_status"] for event in timeline) == sorted(["pending", *[s for s, _ in changes]])
    for event in timeline:
        if event["from_status"]:
            assert event["actor"]["id"] == str(workspace.owner_id)
            assert event["reason"] == f"Correction to {event['to_status']}"
    transactions = funded.get(f"{base}/ledger/?year=2027").json()
    assert (
        sorted(entry["minutes_delta"] for entry in transactions if entry["request"] == pending["id"])
        == [-480] * 3 + [480] * 3
    )


def test_pending_owner_edits_invalidate_stale_reviews_and_allow_withdrawal(session_client, funded, base, pending):
    detail = f"{base}/requests/{pending['id']}/"
    edit = {
        "days": [{"date": "2027-01-06", "unit": "hours", "minutes": 77}],
        "reason": "Rescheduled",
        "updated_at": pending["updated_at"],
    }
    assert session_client.patch(detail, edit, format="json").status_code in (403, 404)
    response = funded.patch(detail, edit, format="json")
    assert response.status_code == 200
    updated = response.json()
    assert updated["total_minutes"] == 77
    assert updated["reason"] == edit["reason"]
    assert updated["days"][0]["local_date"] == "2027-01-06"
    assert funded.patch(detail, edit, format="json").status_code == 409
    stale = {"updated_at": pending["updated_at"]}
    assert session_client.post(f"{detail}approve/", stale, format="json").status_code == 409
    assert session_client.post(f"{detail}reject/", {}, format="json").status_code == 200
    assert session_client.post(f"{detail}cancel/", {}, format="json").status_code == 400
    cancelled = post(funded, f"{detail}cancel/", updated_at=updated["updated_at"])
    assert cancelled["status"] == "cancelled"
    assert session_client.get(detail).status_code == 404
    assert funded.get(detail).json()["status"] == "cancelled"
    assert not Notification.objects.filter(entity_name="annual_leave", entity_identifier=pending["id"]).exists()
    assert session_client.get(f"{base}/requests/?scope=history&year=2027").json() == []
    assert session_client.get(f"{base}/pending-count/").json() == {"count": 0}
    assert [r["status"] for r in funded.get(f"{base}/requests/?year=2027").json()] == ["cancelled"]
    assert funded.get(f"{base}/overview/?year=2027").json()["remaining_minutes"] == 5760


def test_approved_request_read_only_for_owner(session_client, funded, base, pending):
    detail = f"{base}/requests/{pending['id']}/"
    approved = post(session_client, f"{detail}approve/", updated_at=pending["updated_at"])
    payload = {"updated_at": approved["updated_at"], "reason": "Updated"}
    assert funded.post(f"{detail}cancel/", payload, format="json").status_code in (403, 409)
    payload["days"] = [{"date": "2027-01-06", "unit": "half_day"}]
    assert funded.patch(detail, payload, format="json").status_code in (403, 409)
    assert funded.get(f"{base}/overview/?year=2027").json()["remaining_minutes"] == 5280
    assert [r["id"] for r in session_client.get(f"{base}/requests/?scope=history&year=2027").json()] == [pending["id"]]
    result = post(session_client, f"{detail}cancel/", reason="No longer needed")
    assert result["status"] == "cancelled"
    assert [r["status"] for r in session_client.get(f"{base}/requests/?scope=history&year=2027").json()] == [
        "cancelled"
    ]
    assert funded.get(f"{base}/overview/?year=2027").json()["remaining_minutes"] == 5760


def test_range_skips_weekends_and_holidays_but_explicit_dates_must_be_workdays(session_client, base, period, funded):
    assert period["working_days"] == [0, 1, 2, 3, 4]
    assert period["holidays"] == []
    detail = f"{base}/periods/{period['id']}/"
    holiday = {"date": "2027-01-11", "name": "Office closed"}
    for invalid in (
        {"working_days": []},
        {"working_days": [1, 1]},
        {"working_days": [7]},
        {"holidays": [holiday, holiday]},
        {"holidays": [holiday | {"name": "Invalid\x00name"}]},
        {"holidays": [holiday | {"date": "2027-02-30"}]},
        {"holidays": [holiday | {"date": "2028-01-11"}]},
    ):
        assert session_client.patch(detail, invalid, format="json").status_code == 400
    assert session_client.patch(detail, {"holidays": [holiday]}, format="json").status_code == 200
    requests = f"{base}/requests/"
    span = {"date": "2027-01-08", "end_date": "2027-01-12", "unit": "full_day"}
    preview = post(funded, f"{requests}preview/", days=[span])
    assert [day["date"] for day in preview["days"]] == ["2027-01-08", "2027-01-12"]
    assert preview["total_minutes"] == 960
    invalid_spans = [
        [{"date": "2027-01-09", "unit": "full_day"}],
        [{"date": "2027-01-11", "unit": "full_day"}],
        [span | {"date": "2027-01-09", "end_date": "2027-01-11"}],
        [span | {"end_date": "2027-01-07"}],
        [span, {"date": "2027-01-08", "unit": "half_day"}],
    ]
    for days in invalid_spans:
        assert funded.post(requests, {"days": days, "reason": "Trip"}, format="json").status_code == 400
    created = post(funded, requests, days=[span], reason="Trip")
    assert created["total_minutes"] == 960
    assert session_client.patch(detail, {"working_days": [0, 1, 2, 3, 5]}, format="json").status_code == 200
    assert session_client.post(f"{requests}{created['id']}/approve/").status_code == 200
    saturday = post(funded, f"{requests}preview/", days=[{"date": "2027-01-09", "unit": "full_day"}])
    assert saturday["total_minutes"] == 480


def test_reason_and_whole_minutes_required_and_overdraw_blocks_submit_and_edit(session_client, base, funded, employee):
    requests = f"{base}/requests/"
    day = {"date": "2027-02-01", "unit": "hours", "minutes": 1}
    for reason in ("", "   ", "a" * 501):
        assert funded.post(requests, {"days": [day], "reason": reason}, format="json").status_code == 400
    assert funded.post(requests, {"days": [day]}, format="json").status_code == 400
    for minutes in (-1, 0, 0.5, 481):
        payload = {"days": [day | {"minutes": minutes}], "reason": "Trip"}
        assert funded.post(requests, payload, format="json").status_code == 400
    post(
        session_client,
        f"{base}/balances/adjust/",
        employee_id=str(employee.id),
        year=2027,
        days=-11.5,
        reason="Correction",
    )
    too_much = {"days": [day | {"minutes": 241}], "reason": "Trip"}
    preview = post(funded, f"{requests}preview/", days=too_much["days"])
    assert preview["breakdown_by_year"][0]["after_minutes"] == -1
    assert funded.post(requests, too_much, format="json").status_code == 400
    created = post(funded, requests, days=[day], reason="Trip")
    detail = f"{requests}{created['id']}/"
    assert funded.patch(detail, too_much, format="json").status_code == 400
    assert funded.get(detail).json()["total_minutes"] == 1
    assert funded.get(f"{base}/overview/?year=2027").json()["pending_minutes"] == 1


def test_notifications_route_to_active_reviewers_then_employee_without_private_reasons(
    workspace, base, session_client, employee, funded
):
    manager = WorkspaceMemberFactory(workspace=workspace, role=15)
    WorkspaceMemberFactory(workspace=workspace, role=15)
    WorkspaceMemberFactory(workspace=workspace, role=20, is_active=False)
    post(session_client, f"{base}/manager-assignments/", manager_id=str(manager.id), employee_id=str(employee.id))
    payload = {"days": [{"date": "2027-02-01", "unit": "half_day"}], "reason": "Private absence reason"}
    request = post(funded, f"{base}/requests/", **payload)
    notices = Notification.objects.filter(
        workspace=workspace, entity_identifier=request["id"], entity_name="annual_leave"
    )
    reviewers = [workspace.owner_id, manager.member_id]
    assert sorted(notices.values_list("receiver_id", flat=True)) == sorted(reviewers)
    previous = list(notices.values_list("id", flat=True))
    inbox = f"/api/workspaces/{workspace.slug}/users/notifications/"
    [approval] = session_client.get(inbox).json()
    assert approval["entity_name"] == "annual_leave"
    assert approval["entity_identifier"] == request["id"]
    detail = f"{base}/requests/{request['id']}/"
    edit = funded.patch(detail, payload | {"reason": "Private absence rescheduled"}, format="json")
    assert edit.status_code == 200
    assert not notices.filter(id__in=previous).exists()
    assert sorted(notices.values_list("receiver_id", flat=True)) == sorted(reviewers)
    for notice in notices.values():
        assert "Private" not in str(notice)
        assert notice["project_id"] is None
        assert notice["data"] == {"year": 2027, "tab": "approvals"}
    post(client_for(manager), f"{detail}reject/", reason="Private rejection reason")
    assert session_client.get(inbox).json() == []
    decision = notices.values().get()
    assert decision["receiver_id"] == employee.member_id
    assert decision["data"] == {"year": 2027, "tab": "history"}
    assert "Private" not in str(decision)
    assert [row["id"] for row in funded.get(inbox).json()] == [str(decision["id"])]
