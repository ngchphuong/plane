# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from collections import Counter

from django.db import transaction
from django.db.models import F, Sum
from django.conf import settings
from django.utils import timezone
from rest_framework import serializers

from plane.db.models import Issue, IssueWorkLog
from plane.utils.content_validator import validate_html_content

MAX_MINUTES = 2_147_483_647


class WorkLogSerializer(serializers.Serializer):
    minutes = serializers.IntegerField(min_value=1, max_value=MAX_MINUTES)
    started_at = serializers.DateTimeField()
    description_html = serializers.CharField(allow_blank=True, required=False)
    remaining_action = serializers.ChoiceField(choices=["auto", "keep", "set", "reduce"], required=False)
    remaining_minutes = serializers.IntegerField(min_value=0, max_value=MAX_MINUTES, required=False)

    def validate_description_html(self, value):
        valid, error, clean_html = validate_html_content(value)
        if not valid:
            raise serializers.ValidationError(error)
        return clean_html or ""

    def validate(self, attrs):
        # A partial issue PATCH still needs a complete new work log.
        if self.parent is not None and not {"minutes", "started_at"} <= attrs.keys():
            raise serializers.ValidationError("Minutes and start time are required.")
        action = attrs.get("remaining_action", "auto")
        if action in ("set", "reduce"):
            if "remaining_minutes" not in attrs or (action == "reduce" and not attrs["remaining_minutes"]):
                raise serializers.ValidationError({"remaining_minutes": "Enter a valid duration."})
        return attrs


def change_log(issue, actor_id, data, *, log=None, delete=False):
    """The caller holds the issue row lock until both the log and the totals are saved."""
    previous = log.minutes if log else 0
    data = data.copy()
    action = data.pop("remaining_action", "auto")
    amount = data.pop("remaining_minutes", None)
    if delete:
        log.delete()
    elif log is None:
        log = IssueWorkLog(issue=issue, **data)
        log.save(created_by_id=actor_id)
    else:
        for field, value in data.items():
            setattr(log, field, value)
        log.updated_by_id = actor_id
        log.save(disable_auto_set_user=True)

    total = issue.work_logs.aggregate(total=Sum("minutes", default=0))["total"]
    remaining = issue.remaining_minutes
    if action == "set":
        remaining = amount
    elif action == "reduce":
        remaining = max(0, (remaining or 0) - amount)
    elif action == "auto" and remaining is not None:
        # Recompute automatic estimates after overruns; preserve explicit adjustments otherwise.
        if issue.estimated_minutes is not None and remaining == max(0, issue.estimated_minutes - issue.actual_minutes):
            remaining = max(0, issue.estimated_minutes - total)
        else:
            delta = -previous if delete else data.get("minutes", previous) - previous
            remaining = min(MAX_MINUTES, max(0, remaining - delta))
    issue.actual_minutes = total
    issue.remaining_minutes = remaining
    return log


def queue_work_log_activity(*, issue_id, project_id, actor_id, payload):
    """Publish work-log notifications only after the surrounding DB transaction commits."""
    from django.core.serializers.json import DjangoJSONEncoder
    from plane.bgtasks.issue_activities_task import issue_activity
    import json

    action = payload["work_log"]["action"]
    transaction.on_commit(
        lambda: issue_activity.delay(
            type=f"worklog.activity.{action}",
            requested_data=json.dumps(payload, cls=DjangoJSONEncoder),
            current_instance=None,
            issue_id=str(issue_id),
            actor_id=str(actor_id),
            project_id=str(project_id),
            epoch=int(timezone.now().timestamp()),
            notification=True,
            origin=settings.APP_BASE_URL or settings.WEB_URL,
        )
    )


def update_issue_work_time(instance, data, actor_id):
    # A regular issue update also writes every column. Reload under lock so it cannot overwrite a concurrent log.
    issue = Issue.objects.select_for_update().get(pk=instance.pk, project_id=instance.project_id)
    if "state" in data and instance.state_id != issue.state_id:
        raise serializers.ValidationError({"state": "Issue state changed. Please refresh and try again."})
    estimate = data.get("estimated_minutes", issue.estimated_minutes)
    if estimate != issue.estimated_minutes:
        issue.estimated_minutes = estimate
        issue.remaining_minutes = None if estimate is None else max(0, estimate - issue.actual_minutes)
    if "work_log" in data:
        work_log_data = data.pop("work_log")
        previous_minutes = None
        work_log = change_log(issue, actor_id, work_log_data)
        action = "updated" if work_log_data.get("id") else "created"
        issue._work_log_event = {
            "action": action,
            "id": str(work_log.pk),
            "minutes": work_log.minutes,
            "old_minutes": previous_minutes,
        }
    # Keep the serializer instance in sync so its normal save does not overwrite totals.
    instance.estimated_minutes = issue.estimated_minutes
    instance.actual_minutes = issue.actual_minutes
    instance.remaining_minutes = issue.remaining_minutes
    return instance


def time_summary(issue):
    return {
        "estimated_minutes": issue.estimated_minutes,
        "actual_minutes": issue.actual_minutes,
        "remaining_minutes": issue.remaining_minutes,
    }


def work_log_snapshot(issue):
    results = list(
        issue.work_logs.values(
            "id", "minutes", "started_at", "description_html", "created_at", "updated_at", user_id=F("created_by_id")
        )
    )
    by_user = Counter()
    for row in results:
        by_user[row["user_id"]] += row["minutes"]
    total = sum(by_user.values())
    # Allocate tenths by largest remainder so even 3 equal contributors add up to 100.0%.
    shares = {user: minutes * 1000 // total for user, minutes in by_user.items()}
    ranked = sorted(by_user, key=lambda user: by_user[user] * 1000 % total, reverse=True)
    for user in ranked[: 1000 - sum(shares.values())]:
        shares[user] += 1
    contributors = [
        {"user_id": user, "minutes": minutes, "percentage": shares[user] / 10}
        for user, minutes in by_user.most_common()
    ]
    return {**time_summary(issue), "actual_minutes": total, "results": results, "contributors": contributors}
