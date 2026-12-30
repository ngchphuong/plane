# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from plane.db.models import (
    AnnualLeaveBalance,
    AnnualLeaveLedgerEntry,
    AnnualLeaveManagerAssignment,
    AnnualLeavePeriod,
    AnnualLeaveRequest,
    AnnualLeaveRequestDay,
)

from .base import BaseSerializer
from .user import UserLiteSerializer


class AnnualLeavePeriodSerializer(BaseSerializer):
    class Meta:
        model = AnnualLeavePeriod
        fields = "__all__"
        read_only_fields = ["id", "workspace", "created_by", "updated_by", "created_at", "updated_at", "deleted_at"]


class AnnualLeaveRequestDaySerializer(BaseSerializer):
    class Meta:
        model = AnnualLeaveRequestDay
        fields = "__all__"
        read_only_fields = [
            "id",
            "request",
            "balance",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
            "deleted_at",
        ]


class AnnualLeaveRequestSerializer(BaseSerializer):
    employee = UserLiteSerializer(source="employee.member", read_only=True)
    days = AnnualLeaveRequestDaySerializer(many=True, read_only=True)

    class Meta:
        model = AnnualLeaveRequest
        fields = "__all__"
        read_only_fields = [
            "id",
            "employee",
            "status",
            "decided_at",
            "decided_by",
            "cancelled_at",
            "cancelled_by",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
            "deleted_at",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["total_minutes"] = sum(day.minutes for day in instance.days.all())
        return data


class AnnualLeaveBalanceSerializer(BaseSerializer):
    employee = UserLiteSerializer(source="employee.member", read_only=True)

    class Meta:
        model = AnnualLeaveBalance
        fields = "__all__"
        read_only_fields = [
            "id",
            "period",
            "employee",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
            "deleted_at",
        ]


class AnnualLeaveLedgerEntrySerializer(BaseSerializer):
    actor = UserLiteSerializer(read_only=True)

    class Meta:
        model = AnnualLeaveLedgerEntry
        fields = "__all__"
        read_only_fields = "__all__"


class AnnualLeaveManagerAssignmentSerializer(BaseSerializer):
    manager = UserLiteSerializer(source="manager.member", read_only=True)
    employee = UserLiteSerializer(source="employee.member", read_only=True)

    class Meta:
        model = AnnualLeaveManagerAssignment
        fields = "__all__"
        read_only_fields = [
            "id",
            "manager",
            "employee",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
            "deleted_at",
        ]
