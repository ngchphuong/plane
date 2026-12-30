/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { isAxiosError } from "axios";
import type { AxiosRequestConfig } from "axios";
import { API_BASE_URL } from "@plane/constants";
import type {
  IAnnualLeaveBalance,
  IAnnualLeaveLedgerEntry,
  IAnnualLeaveManagerAssignment,
  IAnnualLeaveOverview,
  IAnnualLeavePeriod,
  IAnnualLeavePreview,
  IAnnualLeaveRequest,
  IAnnualLeaveRequestDetail,
  TAnnualLeaveRequestStatus,
  TAnnualLeaveRequestUnit,
} from "@plane/types";
import { APIService } from "@/services/api.service";

export interface IAnnualLeaveDayPayload {
  date: string;
  unit: TAnnualLeaveRequestUnit;
  minutes?: number;
  end_date?: string;
}

export interface IAnnualLeaveRangePayload {
  from_date: string;
  from_time: string;
  to_date: string;
  to_time: string;
  reason?: string;
  updated_at?: string;
}

export const pendingCountKey = (slug: string, userId: string) => ["annual-leave-pending", slug, userId] as const;

interface IPeriodInput {
  name: string;
  year: number;
  default_day_hours: number;
  is_default: boolean;
  working_days?: IAnnualLeavePeriod["working_days"];
  holidays?: IAnnualLeavePeriod["holidays"];
  work_start?: string;
  lunch_start?: string;
  lunch_end?: string;
  work_end?: string;
}

interface IBalanceChange {
  employee_id: string;
  year: number;
  days: number;
  reason: string;
  idempotency_key: string;
}

// Validation errors for a multi-day request are grouped by day, then field.
function validationMessage(value: unknown): string | undefined {
  if (typeof value === "string") return value;
  if (value && typeof value === "object") {
    for (const field of Object.values(value)) {
      const message = validationMessage(field);
      if (message) return message;
    }
  }
}

export class AnnualLeaveService extends APIService {
  private readonly path: string;

  constructor(workspaceSlug: string) {
    super(API_BASE_URL);
    this.path = `/api/workspaces/${encodeURIComponent(workspaceSlug)}/annual-leave/`;
  }

  private async send<T>(path: string, config: AxiosRequestConfig = {}): Promise<T> {
    try {
      const response = await this.request({ url: this.path + path, ...config });
      return response.data;
    } catch (error) {
      const body = isAxiosError(error) && error.response?.data;
      if (body && typeof body === "object") {
        const message = validationMessage(body);
        if (message) throw new Error(message, { cause: error });
      }
      throw error;
    }
  }

  getPeriods() {
    return this.send<IAnnualLeavePeriod[]>("periods/");
  }

  openPeriod(data: IPeriodInput) {
    return this.send<IAnnualLeavePeriod>("periods/", { method: "POST", data });
  }

  updatePeriod(id: string, data: Partial<Omit<IPeriodInput, "year">>) {
    return this.send<IAnnualLeavePeriod>(`periods/${id}/`, { method: "PATCH", data });
  }

  getOverview(year: number) {
    return this.send<IAnnualLeaveOverview>("overview/", { params: { year } });
  }

  getRequests(year: number, scope?: "approvals" | "history") {
    return this.send<IAnnualLeaveRequest[]>("requests/", { params: { year, scope } });
  }

  getRequest(id: string) {
    return this.send<IAnnualLeaveRequestDetail>(`requests/${id}/`);
  }

  getPendingCount() {
    return this.send<{ count: number }>("pending-count/");
  }

  previewRequest(payload: IAnnualLeaveDayPayload[] | IAnnualLeaveRangePayload) {
    return this.send<IAnnualLeavePreview>("requests/preview/", {
      method: "POST",
      data: Array.isArray(payload) ? { days: payload } : payload,
    });
  }

  createRequest(payload: IAnnualLeaveDayPayload[] | IAnnualLeaveRangePayload, reason?: string) {
    const data = Array.isArray(payload)
      ? { days: payload, reason }
      : { ...payload, ...(reason === undefined ? {} : { reason }) };
    return this.send<IAnnualLeaveRequest>("requests/", {
      method: "POST",
      data,
    });
  }

  updateRequest(
    id: string,
    payload: IAnnualLeaveDayPayload[] | IAnnualLeaveRangePayload,
    reason?: string,
    updated_at?: string
  ) {
    const data = {
      ...(Array.isArray(payload) ? { days: payload } : payload),
      ...(reason === undefined ? {} : { reason }),
      ...(updated_at === undefined ? {} : { updated_at }),
    };
    return this.send<IAnnualLeaveRequest>(`requests/${id}/`, {
      method: "PATCH",
      data,
    });
  }

  requestAction(id: string, action: "approve" | "reject" | "cancel", reason: string, updated_at: string) {
    return this.send<IAnnualLeaveRequest>(`requests/${id}/${action}/`, {
      method: "POST",
      data: { reason, updated_at },
    });
  }

  changeStatus(id: string, status: TAnnualLeaveRequestStatus, reason: string, updated_at: string) {
    return this.send<IAnnualLeaveRequest>(`requests/${id}/status/`, {
      method: "POST",
      data: { status, reason, updated_at },
    });
  }

  getLedger(year: number) {
    return this.send<IAnnualLeaveLedgerEntry[]>("ledger/", { params: { year } });
  }

  getBalances(year: number) {
    return this.send<IAnnualLeaveBalance[]>("balances/", { params: { year } });
  }

  changeBalance(action: "grant" | "adjust", data: IBalanceChange) {
    return this.send<IAnnualLeaveBalance>(`balances/${action}/`, { method: "POST", data });
  }

  getManagerAssignments() {
    return this.send<IAnnualLeaveManagerAssignment[]>("manager-assignments/");
  }

  createManagerAssignment(managerId: string, employeeId: string) {
    return this.send<IAnnualLeaveManagerAssignment>("manager-assignments/", {
      method: "POST",
      data: { manager_id: managerId, employee_id: employeeId },
    });
  }

  removeManagerAssignment(id: string) {
    return this.send<void>(`manager-assignments/${id}/`, { method: "DELETE" });
  }
}
