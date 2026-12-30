/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { IUserLite } from "./users";

export type TAnnualLeavePeriodStatus = "open" | "closed";
export type TAnnualLeaveRequestStatus = "pending" | "approved" | "rejected" | "cancelled";
export type TAnnualLeaveRequestUnit = "full_day" | "half_day" | "hours";

export interface IAnnualLeavePeriod {
  id: string;
  workspace: string;
  name: string;
  year: number;
  is_default: boolean;
  status: TAnnualLeavePeriodStatus;
  default_day_minutes: number;
  timezone_name: string;
  working_days: number[];
  holidays: Array<{ date: string; name: string }>;
  work_start: string;
  lunch_start: string;
  lunch_end: string;
  work_end: string;
}

export interface IAnnualLeaveRequestDay {
  id: string;
  balance: string;
  local_date: string;
  minutes: number;
  unit: TAnnualLeaveRequestUnit;
  segments?: Array<[number, number]>;
}

export interface IAnnualLeaveRequest {
  id: string;
  employee: IUserLite;
  status: TAnnualLeaveRequestStatus;
  total_minutes: number;
  created_at: string;
  updated_at: string;
  reason: string;
  decided_by: IUserLite | null;
  decided_at: string | null;
  cancelled_at: string | null;
  rejection_reason: string;
  cancellation_reason: string;
  days: IAnnualLeaveRequestDay[];
}

export interface IAnnualLeaveBreakdown {
  year: number;
  minutes: number;
  remaining_minutes: number;
  day_minutes_snapshot: number;
  after_minutes: number;
}

export interface IAnnualLeaveRequestDetail extends IAnnualLeaveRequest {
  breakdown_by_year: IAnnualLeaveBreakdown[];
  timeline: Array<{
    id: string;
    actor: IUserLite | null;
    created_at: string;
    from_status: TAnnualLeaveRequestStatus | null;
    to_status: TAnnualLeaveRequestStatus;
    reason: string;
  }>;
}

interface IAnnualLeaveTotals {
  granted_minutes: number;
  used_minutes: number;
  remaining_minutes: number;
  day_minutes_snapshot: number;
}

export interface IAnnualLeaveOverview extends IAnnualLeaveTotals {
  year: number;
  period: IAnnualLeavePeriod | null;
  has_grant: boolean;
  pending_minutes: number;
}

export interface IAnnualLeaveBalance extends IAnnualLeaveTotals {
  id: string;
  period: string;
  employee: IUserLite;
}

export interface IAnnualLeaveLedgerEntry {
  id: string;
  balance: string;
  request: string | null;
  entry_type: "grant" | "adjustment" | "deduction" | "refund";
  minutes_delta: number;
  actor: IUserLite | null;
  reason: string;
  created_at: string;
}

export interface IAnnualLeavePreview {
  total_minutes: number;
  breakdown_by_year: IAnnualLeaveBreakdown[];
  from_date?: string;
  from_time?: string;
  to_date?: string;
  to_time?: string;
  days: Array<{
    date: string;
    year: number;
    minutes: number;
    unit: TAnnualLeaveRequestUnit;
    segments?: Array<[number, number]>;
  }>;
}

export interface IAnnualLeaveManagerAssignment {
  id: string;
  manager: IUserLite;
  employee: IUserLite;
}
