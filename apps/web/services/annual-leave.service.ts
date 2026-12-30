/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";
import type {
  IAnnualLeaveBalance,
  IAnnualLeaveOverview,
  IAnnualLeavePeriod,
  IAnnualLeavePreview,
  IAnnualLeaveRequest,
  IAnnualLeaveManagerAssignment,
  IAnnualLeaveLedgerEntry,
} from "@plane/types";
import { APIService } from "@/services/api.service";

export interface IAnnualLeaveDayPayload {
  date: string;
  unit: "full_day" | "half_day" | "hours";
  minutes?: number;
}

export class AnnualLeaveService extends APIService {
  constructor() {
    super(API_BASE_URL);
  }

  async getOverview(workspaceSlug: string, year: number): Promise<IAnnualLeaveOverview> {
    return this.get(`/api/workspaces/${workspaceSlug}/annual-leave/overview/`, { params: { year } })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async getPeriods(workspaceSlug: string): Promise<IAnnualLeavePeriod[]> {
    return this.get(`/api/workspaces/${workspaceSlug}/annual-leave/periods/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async openPeriod(workspaceSlug: string, year: number, defaultDayMinutes: number): Promise<IAnnualLeavePeriod> {
    return this.post(`/api/workspaces/${workspaceSlug}/annual-leave/periods/`, {
      year,
      default_day_minutes: defaultDayMinutes,
    })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async previewRequest(workspaceSlug: string, days: IAnnualLeaveDayPayload[]): Promise<IAnnualLeavePreview> {
    return this.post(`/api/workspaces/${workspaceSlug}/annual-leave/requests/preview/`, { days })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async createRequest(workspaceSlug: string, days: IAnnualLeaveDayPayload[]): Promise<IAnnualLeaveRequest> {
    return this.post(`/api/workspaces/${workspaceSlug}/annual-leave/requests/`, { days })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async getRequests(workspaceSlug: string, year: number): Promise<IAnnualLeaveRequest[]> {
    return this.get(`/api/workspaces/${workspaceSlug}/annual-leave/requests/`, { params: { year } })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async requestAction(workspaceSlug: string, requestId: string, action: "approve" | "reject" | "cancel") {
    return this.post(`/api/workspaces/${workspaceSlug}/annual-leave/requests/${requestId}/${action}/`, {})
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async getBalances(workspaceSlug: string, year: number): Promise<IAnnualLeaveBalance[]> {
    return this.get(`/api/workspaces/${workspaceSlug}/annual-leave/balances/`, { params: { year } })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async grantBalance(workspaceSlug: string, payload: Record<string, unknown>) {
    return this.post(`/api/workspaces/${workspaceSlug}/annual-leave/balances/grant/`, payload)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async adjustBalance(workspaceSlug: string, payload: Record<string, unknown>) {
    return this.post(`/api/workspaces/${workspaceSlug}/annual-leave/balances/adjust/`, payload)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async getManagerAssignments(workspaceSlug: string): Promise<IAnnualLeaveManagerAssignment[]> {
    return this.get(`/api/workspaces/${workspaceSlug}/annual-leave/manager-assignments/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async getLedger(workspaceSlug: string, year: number): Promise<IAnnualLeaveLedgerEntry[]> {
    return this.get(`/api/workspaces/${workspaceSlug}/annual-leave/ledger/`, { params: { year } })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async createManagerAssignment(workspaceSlug: string, managerId: string, employeeId: string) {
    return this.post(`/api/workspaces/${workspaceSlug}/annual-leave/manager-assignments/`, {
      manager_id: managerId,
      employee_id: employeeId,
    })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }
}
