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
}

export interface IAnnualLeaveRequestDay {
  id: string;
  balance: string;
  local_date: string;
  minutes: number;
  unit: TAnnualLeaveRequestUnit;
}

export interface IAnnualLeaveRequest {
  id: string;
  employee: IUserLite;
  status: TAnnualLeaveRequestStatus;
  total_minutes: number;
  created_at: string;
  decided_by: IUserLite | null;
  days: IAnnualLeaveRequestDay[];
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
  breakdown_by_year: Array<{ year: number; minutes: number }>;
  days: Array<{ date: string; year: number; minutes: number; unit: TAnnualLeaveRequestUnit }>;
}

export interface IAnnualLeaveManagerAssignment {
  id: string;
  manager: IUserLite;
  employee: IUserLite;
}
