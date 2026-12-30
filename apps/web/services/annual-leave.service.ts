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
  TAnnualLeaveRequestUnit,
} from "@plane/types";
import { APIService } from "@/services/api.service";

export interface IAnnualLeaveDayPayload {
  date: string;
  unit: TAnnualLeaveRequestUnit;
  hours?: number;
}

interface IPeriodInput {
  name: string;
  year: number;
  default_day_hours: number;
  is_default: boolean;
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

  getRequests(year: number, scope?: "approvals") {
    return this.send<IAnnualLeaveRequest[]>("requests/", { params: { year, scope } });
  }

  previewRequest(days: IAnnualLeaveDayPayload[]) {
    return this.send<IAnnualLeavePreview>("requests/preview/", { method: "POST", data: { days } });
  }

  createRequest(days: IAnnualLeaveDayPayload[]) {
    return this.send<IAnnualLeaveRequest>("requests/", { method: "POST", data: { days } });
  }

  requestAction(id: string, action: "approve" | "reject" | "cancel", reason = "") {
    return this.send<IAnnualLeaveRequest>(`requests/${id}/${action}/`, { method: "POST", data: { reason } });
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
