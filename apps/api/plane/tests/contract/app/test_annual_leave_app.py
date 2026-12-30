# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from plane.db.models import AnnualLeavePeriod, WorkspaceMember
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


def test_invalid_period_edits_preserve_the_default(session_client, base, period):
    detail = f"{base}/periods/{period['id']}/"
    for edit in ({"year": 2028}, {"name": "  "}, {"is_default": False}, {"default_day_hours": 7.75}):
        assert session_client.patch(detail, edit, format="json").status_code == 400
    assert session_client.get(f"{base}/periods/").json() == [period]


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
    for invalid in ([days[0], days[0]], [days[-1] | {"hours": 1.25}], [days[-1] | {"hours": 9}]):
        assert client.post(f"{base}/requests/", {"days": invalid}, format="json").status_code == 400
    preview = post(client, f"{base}/requests/preview/", days=days)
    assert [day["minutes"] for day in preview["days"]] == [480, 240, 150]
    assert preview["breakdown_by_year"] == [{"year": 2027, "minutes": 870}]
    request = post(client, f"{base}/requests/", days=days)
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
    assert client.post(requests, {"days": days}, format="json").status_code == 400
    assert client.get(f"{requests}?year=2027").json() == []
    post(session_client, f"{base}/balances/grant/", employee_id=str(employee.id), year=2028, days=1)
    preview = post(client, f"{requests}preview/", days=days)
    assert preview["breakdown_by_year"] == [{"year": 2027, "minutes": 480}, {"year": 2028, "minutes": 225}]
    request = post(client, requests, days=days)
    assert request["total_minutes"] == 705
    for year, pending in [(2027, 480), (2028, 225)]:
        assert client.get(f"{base}/overview/?year={year}").json()["pending_minutes"] == pending
        assert [r["id"] for r in client.get(f"{requests}?year={year}").json()] == [request["id"]]


@pytest.mark.parametrize(("role", "active"), [(5, True), (20, False)])
def test_guest_or_inactive_admin_has_no_access(base, workspace, role, active):
    client = client_for(WorkspaceMemberFactory(workspace=workspace, role=role, is_active=active))
    assert client.get(f"{base}/periods/").status_code == 403
    assert client.get(f"{base}/requests/?year=2027").status_code == 403
    assert client.get(f"{base}/ledger/?year=2027").status_code == 403


def test_admin_history_and_ledger_stay_personal(session_client, base, period, employee, workspace):
    admin = WorkspaceMember.objects.get(workspace=workspace, member=workspace.owner)
    days = [{"date": "2027-02-01", "unit": "full_day"}]
    for person in (admin, employee):
        post(session_client, f"{base}/balances/grant/", employee_id=str(person.pk), year=2027, days=2)
    mine = post(session_client, f"{base}/requests/", days=days)
    client = client_for(employee)
    team = post(client, f"{base}/requests/", days=days)
    assert session_client.post(f"{base}/requests/{mine['id']}/approve/").status_code == 403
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
    assigned = post(client_for(employee), f"{base}/requests/", days=days)
    unrelated = post(client_for(other), f"{base}/requests/", days=days)
    queue = lead.get(f"{base}/requests/?scope=approvals&year=2027").json()
    assert [r["id"] for r in queue] == [assigned["id"]]
    assert lead.get(f"{base}/requests/?year=2027").json() == []
    assert lead.get(f"{base}/ledger/?year=2027").json() == []
    assert lead.post(f"{base}/requests/{unrelated['id']}/approve/").status_code in (403, 404)
    rejected = post(lead, f"{base}/requests/{assigned['id']}/reject/", reason="Coverage")
    assert rejected["status"] == "rejected"
    assert client_for(employee).get(f"{base}/overview/?year=2027").json()["remaining_minutes"] == 960

    assert session_client.delete(f"{assignments}{assignment['id']}/").status_code == 204
    assert lead.get(f"{base}/requests/?scope=approvals&year=2027").status_code == 403


def test_request_actions_cannot_cross_workspaces_even_for_shared_admin(
    session_client, base, period, employee, workspace
):
    post(session_client, f"{base}/balances/grant/", employee_id=str(employee.id), year=2027, days=1)
    days = [{"date": "2027-03-01", "unit": "full_day"}]
    request = post(client_for(employee), f"{base}/requests/", days=days)
    other = WorkspaceFactory(owner=workspace.owner)
    WorkspaceMemberFactory(workspace=other, member=workspace.owner, role=20)
    requests = f"/api/workspaces/{other.slug}/annual-leave/requests/"
    assert session_client.get(f"{requests}?year=2027&scope=approvals").json() == []
    detail = f"{requests}{request['id']}/"
    assert session_client.get(detail).status_code in (403, 404)
    for action in ("approve", "reject", "cancel"):
        assert session_client.post(f"{detail}{action}/").status_code in (403, 404)
    assert client_for(employee).get(f"{base}/requests/{request['id']}/").json()["status"] == "pending"
