/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

export type TAnnualLeavePeriodStatus = "open" | "closed";
export type TAnnualLeaveRequestStatus = "pending" | "approved" | "rejected" | "cancelled";
export type TAnnualLeaveRequestUnit = "full_day" | "half_day" | "hours";

export interface IAnnualLeavePeriod {
  id: string;
  workspace: string;
  year: number;
  status: TAnnualLeavePeriodStatus;
  default_day_minutes: number;
  timezone_name: string;
}

export interface IAnnualLeaveRequestDay {
  id: string;
  request: string;
  period: string;
  local_date: string;
  minutes: number;
  unit: TAnnualLeaveRequestUnit;
  day_minutes_basis: number;
}

export interface IAnnualLeaveRequest {
  id: string;
  employee: { id: string; display_name?: string; first_name?: string; last_name?: string; email?: string };
  status: TAnnualLeaveRequestStatus;
  total_minutes: number;
  submitted_at: string;
  days: IAnnualLeaveRequestDay[];
}

export interface IAnnualLeaveOverview {
  year: number;
  period: IAnnualLeavePeriod | null;
  granted_minutes: number;
  used_minutes: number;
  remaining_minutes: number;
  pending_minutes: number;
  day_minutes_snapshot: number;
}

export interface IAnnualLeaveBalance {
  id: string;
  period: string;
  employee: { id: string; display_name?: string; first_name?: string; last_name?: string; email?: string };
  granted_minutes: number;
  used_minutes: number;
  remaining_minutes: number;
  day_minutes_snapshot: number;
}

export interface IAnnualLeaveLedgerEntry {
  id: string;
  balance: string;
  request: string | null;
  entry_type: "grant" | "adjustment" | "deduction" | "refund";
  minutes_delta: number;
  actor: { id: string; first_name?: string; last_name?: string; email?: string } | null;
  created_at: string;
}

export interface IAnnualLeavePreview {
  total_minutes: number;
  breakdown_by_year: Array<{ year: number; minutes: number }>;
  days: Array<{ date: string; year: number; minutes: number; unit: TAnnualLeaveRequestUnit }>;
}

export interface IAnnualLeaveManagerAssignment {
  id: string;
  manager: { id: string; display_name?: string; first_name?: string; last_name?: string; email?: string };
  employee: { id: string; display_name?: string; first_name?: string; last_name?: string; email?: string };
}
