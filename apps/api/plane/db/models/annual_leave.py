# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from plane.app.services.annual_leave_calendar import default_working_days

from .base import BaseModel


class AnnualLeavePeriod(BaseModel):
    class Status(models.TextChoices):
        OPEN = "open"
        CLOSED = "closed"

    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE)
    year = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=120)
    is_default = models.BooleanField(default=False)
    status = models.CharField(max_length=8, choices=Status, default=Status.OPEN)
    default_day_minutes = models.PositiveSmallIntegerField()
    work_start = models.CharField(max_length=5, default="08:00")
    lunch_start = models.CharField(max_length=5, default="12:00")
    lunch_end = models.CharField(max_length=5, default="13:00")
    work_end = models.CharField(max_length=5, default="17:00")
    working_days = models.JSONField(default=default_working_days)
    holidays = models.JSONField(default=list, blank=True)
    timezone_name = models.CharField(max_length=64)

    class Meta:
        db_table = "annual_leave_periods"
        ordering = ("-year",)
        constraints = [
            models.UniqueConstraint(fields=["workspace", "year"], name="leave_workspace_year"),
            models.UniqueConstraint(
                fields=["workspace"],
                condition=Q(is_default=True, deleted_at__isnull=True),
                name="leave_workspace_default",
            ),
            models.CheckConstraint(condition=Q(year__range=(2000, 9999)), name="leave_valid_year"),
            models.CheckConstraint(condition=Q(default_day_minutes__range=(30, 1440)), name="leave_valid_day"),
        ]


class AnnualLeaveBalance(BaseModel):
    """Conversion fixed at grant. Amounts come exclusively from ledger entries."""

    period = models.ForeignKey(AnnualLeavePeriod, on_delete=models.CASCADE, related_name="balances")
    employee = models.ForeignKey("db.WorkspaceMember", on_delete=models.CASCADE, related_name="leave_balances")
    day_minutes_snapshot = models.PositiveSmallIntegerField()

    class Meta:
        db_table = "annual_leave_balances"
        constraints = [
            models.UniqueConstraint(fields=["period", "employee"], name="leave_period_employee"),
            models.CheckConstraint(condition=Q(day_minutes_snapshot__range=(30, 1440)), name="leave_valid_basis"),
        ]


class AnnualLeaveRequest(BaseModel):
    class Status(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        REJECTED = "rejected"
        CANCELLED = "cancelled"

    employee = models.ForeignKey("db.WorkspaceMember", on_delete=models.CASCADE, related_name="leave_requests")
    reason = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING)
    decided_at = models.DateTimeField(null=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    cancelled_at = models.DateTimeField(null=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    rejection_reason = models.CharField(max_length=500, blank=True)
    cancellation_reason = models.CharField(max_length=500, blank=True)
    from_date = models.DateField(null=True, blank=True)
    from_time = models.CharField(max_length=5, null=True, blank=True)
    to_date = models.DateField(null=True, blank=True)
    to_time = models.CharField(max_length=5, null=True, blank=True)
    working_hours_snapshot = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "annual_leave_requests"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["employee", "status"])]


class AnnualLeaveRequestEvent(BaseModel):
    request = models.ForeignKey(AnnualLeaveRequest, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    from_status = models.CharField(max_length=10, choices=AnnualLeaveRequest.Status, null=True)
    to_status = models.CharField(max_length=10, choices=AnnualLeaveRequest.Status)
    reason = models.CharField(max_length=500, blank=True)

    class Meta:
        db_table = "annual_leave_request_events"
        ordering = ("created_at",)


class AnnualLeaveRequestDay(BaseModel):
    class Unit(models.TextChoices):
        FULL_DAY = "full_day"
        HALF_DAY = "half_day"
        HOURS = "hours"

    request = models.ForeignKey(AnnualLeaveRequest, on_delete=models.CASCADE, related_name="days")
    balance = models.ForeignKey(AnnualLeaveBalance, on_delete=models.CASCADE, related_name="days")
    local_date = models.DateField()
    minutes = models.PositiveSmallIntegerField()
    unit = models.CharField(max_length=10, choices=Unit)
    segments = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = "annual_leave_request_days"
        ordering = ("local_date",)
        indexes = [models.Index(fields=["balance", "local_date"])]
        constraints = [
            models.UniqueConstraint(
                fields=["request", "local_date"], condition=Q(deleted_at__isnull=True), name="leave_request_date"
            ),
            models.CheckConstraint(condition=Q(minutes__range=(1, 1440)), name="leave_day_minutes"),
        ]


class AnnualLeaveLedgerEntry(BaseModel):
    class Kind(models.TextChoices):
        GRANT = "grant"
        ADJUSTMENT = "adjustment"
        DEDUCTION = "deduction"
        REFUND = "refund"

    balance = models.ForeignKey(AnnualLeaveBalance, on_delete=models.CASCADE, related_name="entries")
    request = models.ForeignKey(AnnualLeaveRequest, on_delete=models.CASCADE, null=True, related_name="entries")
    event = models.ForeignKey(AnnualLeaveRequestEvent, on_delete=models.CASCADE, null=True, related_name="entries")
    entry_type = models.CharField(max_length=10, choices=Kind)
    minutes_delta = models.IntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    reason = models.CharField(max_length=500, blank=True)
    idempotency_key = models.UUIDField(null=True)

    class Meta:
        db_table = "annual_leave_ledger_entries"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(fields=["balance"], condition=Q(entry_type="grant"), name="leave_initial_grant"),
            models.UniqueConstraint(fields=["balance", "event"], name="leave_single_event_posting"),
            models.UniqueConstraint(fields=["balance", "idempotency_key"], name="leave_idempotent_change"),
            models.CheckConstraint(
                condition=(
                    Q(entry_type="grant", minutes_delta__gt=0, request__isnull=True)
                    | (Q(entry_type="adjustment", request__isnull=True) & ~Q(minutes_delta=0) & ~Q(reason=""))
                    | Q(entry_type="deduction", minutes_delta__lt=0, request__isnull=False)
                    | Q(entry_type="refund", minutes_delta__gt=0, request__isnull=False)
                ),
                name="leave_entry_sign_and_request",
            ),
        ]


class AnnualLeaveManagerAssignment(BaseModel):
    manager = models.ForeignKey("db.WorkspaceMember", on_delete=models.CASCADE, related_name="leave_reports")
    employee = models.ForeignKey("db.WorkspaceMember", on_delete=models.CASCADE, related_name="leave_managers")

    class Meta:
        db_table = "annual_leave_manager_assignments"
        constraints = [
            models.UniqueConstraint(
                fields=["manager", "employee"], condition=Q(deleted_at__isnull=True), name="leave_active_assignment"
            ),
            models.CheckConstraint(condition=~Q(manager=F("employee")), name="leave_no_self_assignment"),
        ]
