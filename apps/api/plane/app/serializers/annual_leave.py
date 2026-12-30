# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from decimal import Decimal

from rest_framework import serializers

from plane.app.services.annual_leave_calendar import validate_calendar
from plane.db.models import (
    AnnualLeaveBalance,
    AnnualLeaveLedgerEntry,
    AnnualLeaveManagerAssignment,
    AnnualLeavePeriod,
    AnnualLeaveRequest,
    AnnualLeaveRequestDay,
    AnnualLeaveRequestEvent,
)

from .base import BaseSerializer
from .user import UserLiteSerializer


def hours_field():
    return serializers.DecimalField(
        max_digits=4, decimal_places=2, min_value=Decimal("0.5"), max_value=24, required=False, write_only=True
    )


def duration_minutes(data, hours_key, minutes_key):
    if (hours_key in data) == (minutes_key in data):
        raise serializers.ValidationError(f"Provide exactly one of {hours_key} or {minutes_key}.")
    value = data.pop(hours_key) * 60 if hours_key in data else data[minutes_key]
    if value % 30:
        raise serializers.ValidationError("Hours must be in half-hour steps.")
    return int(value)


class AnnualLeavePeriodSerializer(BaseSerializer):
    year = serializers.IntegerField(min_value=2000, max_value=9999)
    default_day_hours = hours_field()
    default_day_minutes = serializers.IntegerField(min_value=30, max_value=1440, required=False)

    class Meta:
        model = AnnualLeavePeriod
        fields = [
            "id",
            "workspace",
            "name",
            "year",
            "is_default",
            "status",
            "timezone_name",
            "default_day_minutes",
            "default_day_hours",
            "working_days",
            "holidays",
        ]
        read_only_fields = ["workspace", "status", "timezone_name"]
        extra_kwargs = {"name": {"required": False}}

    def validate(self, attrs):
        if self.instance:
            if "year" in attrs and attrs["year"] != self.instance.year:
                raise serializers.ValidationError("The year of a leave period cannot change.")
            if self.instance.is_default and attrs.get("is_default") is False:
                raise serializers.ValidationError("Choose another default period first.")
            if self.instance.status == AnnualLeavePeriod.Status.CLOSED and attrs.get("is_default"):
                raise serializers.ValidationError("A closed period cannot be selected as the default.")
        elif "name" not in attrs:
            if "default_day_minutes" not in attrs:
                raise serializers.ValidationError({"name": "A period name is required."})
            # Clients predating named periods submitted only the year and minutes.
            attrs["name"] = f"Annual Leave {attrs['year']}"
        if not self.instance or "default_day_hours" in attrs or "default_day_minutes" in attrs:
            attrs["default_day_minutes"] = duration_minutes(attrs, "default_day_hours", "default_day_minutes")
        return validate_calendar(attrs, self.instance)


class AnnualLeaveDayInputSerializer(serializers.Serializer):
    date = serializers.DateField()
    unit = serializers.ChoiceField(choices=AnnualLeaveRequestDay.Unit.choices, default=AnnualLeaveRequestDay.Unit.HOURS)
    hours = hours_field()
    minutes = serializers.IntegerField(min_value=1, max_value=1440, required=False)

    def validate(self, attrs):
        if attrs["unit"] == AnnualLeaveRequestDay.Unit.HOURS:
            if "hours" in attrs or "minutes" not in attrs:
                attrs["minutes"] = duration_minutes(attrs, "hours", "minutes")
        return attrs


class AnnualLeaveRequestEventSerializer(BaseSerializer):
    actor = UserLiteSerializer(read_only=True)

    class Meta:
        model = AnnualLeaveRequestEvent
        fields = ["id", "actor", "created_at", "from_status", "to_status", "reason"]
        read_only_fields = fields


class AnnualLeaveBalanceChangeSerializer(serializers.Serializer):
    employee_id = serializers.UUIDField()
    year = serializers.IntegerField(min_value=2000, max_value=9999)
    days = serializers.DecimalField(max_digits=12, decimal_places=6, required=False)
    minutes = serializers.IntegerField(required=False)
    reason = serializers.CharField(max_length=500, allow_blank=True, required=False)
    idempotency_key = serializers.UUIDField(required=False, source="key")


class AnnualLeaveRequestDaySerializer(BaseSerializer):
    class Meta:
        model = AnnualLeaveRequestDay
        fields = ["id", "request", "balance", "local_date", "minutes", "unit"]
        read_only_fields = fields


class AnnualLeaveRequestSerializer(BaseSerializer):
    employee = UserLiteSerializer(source="employee.member", read_only=True)
    decided_by = UserLiteSerializer(read_only=True)
    days = AnnualLeaveRequestDaySerializer(many=True, read_only=True)

    class Meta:
        model = AnnualLeaveRequest
        fields = [
            "id",
            "employee",
            "status",
            "days",
            "reason",
            "created_at",
            "updated_at",
            "decided_by",
            "decided_at",
            "cancelled_by",
            "cancelled_at",
            "rejection_reason",
            "cancellation_reason",
        ]
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["total_minutes"] = sum(day["minutes"] for day in data["days"])
        return data


class AnnualLeaveBalanceSerializer(BaseSerializer):
    employee = UserLiteSerializer(source="employee.member", read_only=True)
    granted_minutes = serializers.IntegerField(read_only=True)
    used_minutes = serializers.IntegerField(read_only=True)
    remaining_minutes = serializers.IntegerField(read_only=True)

    class Meta:
        model = AnnualLeaveBalance
        fields = [
            "id",
            "period",
            "employee",
            "day_minutes_snapshot",
            "granted_minutes",
            "used_minutes",
            "remaining_minutes",
        ]
        read_only_fields = fields


class AnnualLeaveLedgerEntrySerializer(BaseSerializer):
    actor = UserLiteSerializer(read_only=True)

    class Meta:
        model = AnnualLeaveLedgerEntry
        fields = ["id", "balance", "request", "entry_type", "minutes_delta", "reason", "actor", "created_at"]
        read_only_fields = fields


class AnnualLeaveManagerAssignmentSerializer(BaseSerializer):
    manager = UserLiteSerializer(source="manager.member", read_only=True)
    employee = UserLiteSerializer(source="employee.member", read_only=True)

    class Meta:
        model = AnnualLeaveManagerAssignment
        fields = ["id", "manager", "employee"]
        read_only_fields = fields
