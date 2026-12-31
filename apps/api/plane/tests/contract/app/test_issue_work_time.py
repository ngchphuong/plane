# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import pytest

from plane.db.models import Issue, IssueAssignee, ProjectMember, State, WorkspaceMember
from plane.tests.factories import ProjectFactory, ProjectMemberFactory, UserFactory

pytestmark = [pytest.mark.contract, pytest.mark.usefixtures("mock_celery")]


@pytest.fixture
def project(workspace, create_user):
    project = ProjectFactory(workspace=workspace)
    ProjectMemberFactory(project=project, member=create_user, role=15)
    State.objects.create(project=project, name="Todo", default=True)
    return project


@pytest.fixture
def issue(project):
    return Issue.objects.create(project=project, name="Test", estimated_minutes=480)


@pytest.fixture
def review(project):
    return State.objects.create(project=project, name="QA", group="started", require_actual_time_on_entry=True)


def project_url(project):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.pk}/"


LOG = {"minutes": 120, "started_at": "2026-01-02T03:04:05+07:00"}


@pytest.fixture
def logs_url(project, issue):
    return f"{project_url(project)}issues/{issue.pk}/work-logs/"


@pytest.mark.parametrize("public", [False, True])
def test_transition_requires_new_log(request, session_client, project, issue, review, logs_url, public):
    assert session_client.post(logs_url, LOG, format="json").status_code == 201
    client = request.getfixturevalue("api_key_client" if public else "session_client")
    url = f"{project_url(project)}issues/{issue.pk}/"
    if public:
        url = url.replace("/api/", "/api/v1/")
    move = {"state" if public else "state_id": str(review.pk)}
    old_state = issue.state_id
    for extra in (
        {},
        {"actual_minutes": 5},
        {"work_log": {}},
        {"work_log": {"minutes": 1}},
        {"work_log": {**LOG, "minutes": 0}},
    ):
        response = client.patch(url, {**move, **extra}, format="json")
        assert response.status_code == 400, response.data
        assert "work_log" in response.data
        issue.refresh_from_db()
        assert (issue.state_id, issue.actual_minutes, issue.work_logs.count()) == (old_state, 120, 1)
    response = client.patch(url, {**move, "work_log": {**LOG, "minutes": 60}}, format="json")
    assert response.status_code == 200, response.data
    assert (response.data["actual_minutes"], response.data["remaining_minutes"]) == (180, 300)
    if not public:
        assert len(response.data["results"]) == 2
    issue.refresh_from_db()
    assert (issue.state_id, issue.actual_minutes, issue.completed_at) == (review.pk, 180, None)
    assert client.patch(url, {**move, "actual_minutes": 20, "remaining_minutes": 1}, format="json").status_code in (
        200,
        204,
    )
    detail = client.get(url)
    assert (detail.data["estimated_minutes"], detail.data["actual_minutes"], detail.data["remaining_minutes"]) == (
        480,
        180,
        300,
    )


def test_permissions_and_multiple_assignees(session_client, create_user, project, issue, review, logs_url):
    WorkspaceMember.objects.filter(member=create_user).update(role=15)
    url = f"{project_url(project)}issues/{issue.pk}/"
    assert session_client.patch(url, {"estimated_minutes": 60}, format="json").status_code == 403
    assert session_client.post(logs_url, LOG, format="json").status_code == 201
    response = session_client.patch(url, {"state_id": str(review.pk), "work_log": LOG}, format="json")
    assert response.status_code == 200
    other = UserFactory()
    ProjectMemberFactory(member=other, project=project)
    for user in (other, create_user):
        IssueAssignee.objects.create(issue=issue, project=project, assignee=user)
    response = session_client.patch(url, {"actual_minutes": 180, "estimated_minutes": 360}, format="json")
    assert response.status_code == 200, response.data
    assert response.data == {"estimated_minutes": 360, "actual_minutes": 240, "remaining_minutes": 120}
    issue.refresh_from_db()
    assert (issue.actual_minutes, issue.estimated_minutes, issue.issue_assignee.count()) == (240, 360, 2)
    IssueAssignee.objects.filter(issue=issue, assignee=create_user).delete()
    assert session_client.patch(url, {"estimated_minutes": 90}, format="json").status_code == 403
    ProjectMember.objects.filter(project=project, member=create_user).update(role=20)
    assert session_client.patch(url, {"estimated_minutes": 90}, format="json").data["remaining_minutes"] == 0


def test_state_setting_and_completion(session_client, project, issue):
    done = State.objects.create(project=project, name="Done", group="completed")
    assert not done.require_actual_time_on_entry
    response = session_client.patch(
        f"{project_url(project)}states/{done.pk}/", {"require_actual_time_on_entry": True}, format="json"
    )
    assert response.data["require_actual_time_on_entry"] is True
    url = f"{project_url(project)}issues/{issue.pk}/"
    assert session_client.patch(url, {"state_id": str(done.pk)}, format="json").status_code == 400
    payload = {"state_id": str(done.pk), "work_log": LOG}
    assert session_client.patch(url, payload, format="json").status_code == 200
    issue.refresh_from_db()
    assert issue.completed_at is not None
    assert session_client.patch(url, {"state_id": None}, format="json").status_code == 204
    issue.refresh_from_db()
    assert issue.completed_at is None


def test_create_and_validate_minutes(session_client, project, create_user):
    WorkspaceMember.objects.filter(member=create_user).update(role=15)
    url = f"{project_url(project)}issues/"
    payload = {"name": "Time test", "estimated_minutes": 480}
    assert session_client.post(url, payload, format="json").status_code == 403
    payload["assignee_ids"] = [str(create_user.pk)]
    response = session_client.post(url, payload, format="json")
    assert response.status_code == 201, response.data
    assert (response.data["estimated_minutes"], response.data["actual_minutes"]) == (480, 0)
    assert response.data["remaining_minutes"] == 480
    for invalid in (-1, 0, 0.5, 2147483648, "eight"):
        response = session_client.post(url, {**payload, "estimated_minutes": invalid}, format="json")
        assert response.status_code == 400, response.data


def test_null_state_cannot_skip_confirmation(session_client, project, issue, review):
    url = f"{project_url(project)}issues/{issue.pk}/"
    issue.state.require_actual_time_on_entry = True
    issue.state.save()
    issue.state = review
    issue.save()
    response = session_client.patch(url, {"state_id": None}, format="json")
    assert response.status_code == 400
    assert response.data["work_log"] == ["WORK_LOG_REQUIRED"]
    issue.refresh_from_db()
    assert issue.state_id == review.pk


def test_workspace_states_and_grouped_issues(session_client, project, issue, review):
    states = session_client.get(f"/api/workspaces/{project.workspace.slug}/states/")
    assert states.status_code == 200
    flags = {state["id"]: state["require_actual_time_on_entry"] for state in states.json()}
    assert flags[str(review.pk)] is True
    assert flags[str(issue.state_id)] is False

    grouped = session_client.get(f"{project_url(project)}issues/", {"group_by": "state_id"})
    assert grouped.status_code == 200
    row = grouped.json()["results"][str(issue.state_id)]["results"][0]
    assert (row["estimated_minutes"], row["actual_minutes"], row["remaining_minutes"]) == (480, 0, 480)


def test_api_create_as_assignee(api_key_client, project, create_user):
    WorkspaceMember.objects.filter(member=create_user).update(role=15)
    payload = {"name": "Time test", "assignees": [str(create_user.pk)], "estimated_minutes": 2147483647}
    url = project_url(project).replace("/api/", "/api/v1/")
    response = api_key_client.post(f"{url}issues/", payload, format="json")
    assert response.status_code == 201, response.data
    assert response.data["estimated_minutes"] == 2147483647


def test_log_history_totals_and_owner_permissions(session_client, create_user, project, issue, logs_url):
    other = UserFactory()
    ProjectMemberFactory(member=other, project=project, role=15)
    WorkspaceMember.objects.create(member=other, workspace=project.workspace, role=15)
    result = session_client.post(
        logs_url,
        {**LOG, "minutes": 300, "user_id": str(other.pk), "description_html": "<p>Fix</p><script>bad()</script>"},
        format="json",
    )
    assert result.status_code == 201
    log = result.json()["results"][0]
    assert log["user_id"] == str(create_user.pk)
    assert log["description_html"] == "<p>Fix</p>"
    detail = f"{logs_url}{log['id']}/"
    session_client.force_authenticate(user=other)
    assert session_client.patch(detail, LOG, format="json").status_code == 403
    assert session_client.delete(detail).status_code == 403
    response = session_client.post(
        logs_url, {**LOG, "minutes": 180, "started_at": "2026-01-03T00:00:00Z"}, format="json"
    )
    snapshot = response.json()
    assert [row["minutes"] for row in snapshot["results"]] == [180, 300]
    assert (snapshot["actual_minutes"], snapshot["remaining_minutes"]) == (480, 0)
    assert snapshot["contributors"] == [
        {"user_id": str(create_user.pk), "minutes": 300, "percentage": 62.5},
        {"user_id": str(other.pk), "minutes": 180, "percentage": 37.5},
    ]
    other_detail = f"{logs_url}{snapshot['results'][0]['id']}/"
    result = session_client.patch(other_detail, {"minutes": 30}, format="json")
    assert (result.data["actual_minutes"], result.data["remaining_minutes"]) == (330, 150)
    assert result.json() == session_client.get(logs_url).json()
    session_client.force_authenticate(user=create_user)
    result = session_client.patch(other_detail, {"description_html": "<p>test</p>"}, format="json")
    assert result.json()["results"][0]["user_id"] == str(other.pk)
    result = session_client.delete(other_detail)
    assert result.status_code == 200
    assert (result.data["actual_minutes"], result.data["remaining_minutes"]) == (300, 180)
    assert session_client.delete(other_detail).status_code == 404
    assert session_client.delete(detail).data["contributors"] == []
    issue.refresh_from_db()
    assert (issue.actual_minutes, issue.remaining_minutes) == (0, 480)


@pytest.mark.parametrize(
    "extra,expected",
    [
        ({}, 360),
        ({"remaining_action": "keep"}, 480),
        ({"remaining_action": "set", "remaining_minutes": 0}, 0),
        ({"remaining_action": "set", "remaining_minutes": 650}, 650),
        ({"remaining_action": "reduce", "remaining_minutes": 30}, 450),
        ({"remaining_action": "reduce", "remaining_minutes": 610}, 0),
        ({"minutes": 510}, 0),
    ],
)
def test_remaining_actions(session_client, issue, logs_url, extra, expected):
    response = session_client.post(logs_url, {**LOG, **extra}, format="json")
    assert response.status_code == 201
    issue.refresh_from_db()
    assert issue.estimated_minutes == 480
    assert issue.remaining_minutes == expected


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"minutes": 10},
        {**LOG, "started_at": "never"},
        {**LOG, "minutes": 0},
        {**LOG, "minutes": -1},
        {**LOG, "minutes": 1.5},
        {**LOG, "minutes": 2147483648},
        {**LOG, "remaining_action": "unknown"},
        {**LOG, "remaining_action": "set"},
        {**LOG, "remaining_action": "reduce", "remaining_minutes": 0},
    ],
)
def test_invalid_work_log(session_client, logs_url, issue, payload):
    assert session_client.post(logs_url, payload, format="json").status_code == 400
    assert not issue.work_logs.exists()


def test_log_scope_and_guests(session_client, project, issue, create_user, logs_url):
    other = Issue.objects.create(project=project, name="Other")
    log_id = session_client.post(logs_url, LOG, format="json").json()["results"][0]["id"]
    other_url = logs_url.replace(str(issue.pk), str(other.pk))
    assert session_client.delete(f"{other_url}{log_id}/").status_code == 404
    ProjectMember.objects.filter(member=create_user).update(role=5)
    WorkspaceMember.objects.filter(member=create_user).update(role=5)
    assert session_client.post(logs_url, LOG, format="json").status_code == 403
    assert session_client.delete(f"{logs_url}{log_id}/").status_code == 403
    project.guest_view_all_features = False
    project.save()
    assert session_client.get(logs_url).status_code == 403
    project.guest_view_all_features = True
    project.save()
    assert session_client.get(logs_url).status_code == 200
    ProjectMember.objects.filter(member=create_user).update(is_active=False)
    assert session_client.get(logs_url).status_code == 403


def test_migrated_total_has_no_invented_author(session_client, issue, logs_url):
    from importlib import import_module

    from django.apps import apps
    from django.db import connection

    Issue.objects.filter(pk=issue.pk).update(actual_minutes=180)
    migration = import_module("plane.db.migrations.0134_issue_work_logs")
    migration.import_work_time(apps, connection.schema_editor())
    snapshot = session_client.get(logs_url).json()
    assert snapshot["remaining_minutes"] == 300
    assert snapshot["contributors"] == [{"user_id": None, "minutes": 180, "percentage": 100}]
    assert session_client.post(logs_url, LOG, format="json").data["actual_minutes"] == 300
    detail = f"{logs_url}{snapshot['results'][0]['id']}/"
    assert session_client.delete(detail).data["actual_minutes"] == 120


def test_no_estimate_and_rounded_shares(session_client, issue, logs_url):
    Issue.objects.filter(pk=issue.pk).update(remaining_minutes=None, estimated_minutes=None)
    for _ in range(3):
        user = UserFactory()
        ProjectMemberFactory(member=user, project=issue.project, role=15)
        WorkspaceMember.objects.create(member=user, workspace=issue.workspace, role=15)
        session_client.force_authenticate(user=user)
        assert session_client.post(logs_url, LOG, format="json").status_code == 201
    snapshot = session_client.get(logs_url).json()
    assert snapshot["actual_minutes"] == 360
    assert snapshot["remaining_minutes"] is None
    assert sorted(row["percentage"] for row in snapshot["contributors"]) == [33.3, 33.3, 33.4]


@pytest.mark.django_db(transaction=True)
def test_work_log_emits_issue_activity(session_client, logs_url):
    from unittest.mock import patch

    with patch("plane.app.views.issue.work_log.queue_work_log_activity") as activity:
        response = session_client.post(logs_url, LOG, format="json")
    assert response.status_code == 201
    activity.assert_called_once()
    payload = activity.call_args.kwargs
    assert payload["issue_id"]
    assert payload["payload"]["work_log"]["action"] == "created"
