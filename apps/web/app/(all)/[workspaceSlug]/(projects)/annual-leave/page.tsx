/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { Button } from "@makeplane/propel/components/button";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import type { IAnnualLeaveDayPayload } from "@/services/annual-leave.service";
import { AnnualLeaveService } from "@/services/annual-leave.service";
import type { IWorkspaceMember } from "@plane/types";
import { WorkspaceService } from "@/services/workspace.service";
import { PageHead } from "@/components/core/page-title";
import { useUser, useUserPermissions } from "@/hooks/store/user";
import type { Route } from "./+types/page";

const annualLeaveService = new AnnualLeaveService();
const workspaceService = new WorkspaceService();

type LeaveDayForm = IAnnualLeaveDayPayload & { id: number };

const formatMinutes = (minutes: number, dayMinutes: number) => {
  const hours = minutes / 60;
  const days = dayMinutes ? minutes / dayMinutes : 0;
  return `${hours}h (${days.toFixed(2)} days)`;
};

export default function AnnualLeavePage({ params }: Route.ComponentProps) {
  const { workspaceSlug } = params;
  const { t } = useTranslation();
  const { data: currentUser } = useUser();
  const { allowPermissions } = useUserPermissions();
  const isAdmin = allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.WORKSPACE, workspaceSlug);
  const [year, setYear] = useState(new Date().getFullYear());
  const [overview, setOverview] = useState<Awaited<ReturnType<AnnualLeaveService["getOverview"]>> | null>(null);
  const [periods, setPeriods] = useState<Awaited<ReturnType<AnnualLeaveService["getPeriods"]>>>([]);
  const [requests, setRequests] = useState<Awaited<ReturnType<AnnualLeaveService["getRequests"]>>>([]);
  const [ledger, setLedger] = useState<Awaited<ReturnType<AnnualLeaveService["getLedger"]>>>([]);
  const [assignments, setAssignments] = useState<Awaited<ReturnType<AnnualLeaveService["getManagerAssignments"]>>>([]);
  const [members, setMembers] = useState<IWorkspaceMember[]>([]);
  const [days, setDays] = useState<LeaveDayForm[]>([{ id: 1, date: "", unit: "hours", minutes: 480 }]);
  const [preview, setPreview] = useState<Awaited<ReturnType<AnnualLeaveService["previewRequest"]>> | null>(null);
  const [openYear, setOpenYear] = useState(year + 1);
  const [defaultDayMinutes, setDefaultDayMinutes] = useState(480);
  const [grantMemberId, setGrantMemberId] = useState("");
  const [grantMinutes, setGrantMinutes] = useState(480);
  const [grantAction, setGrantAction] = useState<"grant" | "adjust">("grant");
  const [grantReason, setGrantReason] = useState("");
  const [managerId, setManagerId] = useState("");
  const [managedEmployeeId, setManagedEmployeeId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      const [nextOverview, nextPeriods, nextRequests, nextAssignments, nextLedger] = await Promise.all([
        annualLeaveService.getOverview(workspaceSlug, year),
        annualLeaveService.getPeriods(workspaceSlug),
        annualLeaveService.getRequests(workspaceSlug, year),
        annualLeaveService.getManagerAssignments(workspaceSlug),
        annualLeaveService.getLedger(workspaceSlug, year),
      ]);
      setOverview(nextOverview);
      setPeriods(nextPeriods);
      setRequests(nextRequests);
      setAssignments(nextAssignments);
      setLedger(nextLedger);
      if ((isAdmin || nextAssignments.length > 0) && members.length === 0) {
        setMembers(await workspaceService.fetchWorkspaceMembers(workspaceSlug));
      }
    } catch (requestError) {
      setError((requestError as { detail?: string })?.detail || t("annual_leave.load_error"));
    }
  }, [isAdmin, members.length, t, workspaceSlug, year]);

  useEffect(() => {
    void load();
  }, [load]);

  const yearOptions = useMemo(() => {
    const values = new Set(periods.map((period) => period.year));
    values.add(year);
    values.add(year + 1);
    // eslint-disable-next-line unicorn/no-array-sort
    return [...values].sort((a, b) => b - a);
  }, [periods, year]);

  const updateDay = (id: number, updates: Partial<LeaveDayForm>) => {
    setDays((currentDays) => currentDays.map((day) => (day.id === id ? { ...day, ...updates } : day)));
  };

  const handlePreview = async () => {
    setBusy(true);
    setError("");
    try {
      setPreview(await annualLeaveService.previewRequest(workspaceSlug, days));
    } catch (requestError) {
      setError((requestError as { detail?: string })?.detail || t("annual_leave.preview_error"));
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = async () => {
    setBusy(true);
    setError("");
    try {
      await annualLeaveService.createRequest(workspaceSlug, days);
      setDays([{ id: Date.now(), date: "", unit: "hours", minutes: overview?.day_minutes_snapshot || 480 }]);
      setPreview(null);
      await load();
    } catch (requestError) {
      setError((requestError as { detail?: string })?.detail || t("annual_leave.submit_error"));
    } finally {
      setBusy(false);
    }
  };

  const handleAction = async (requestId: string, action: "approve" | "reject" | "cancel") => {
    setBusy(true);
    setError("");
    try {
      await annualLeaveService.requestAction(workspaceSlug, requestId, action);
      await load();
    } catch (requestError) {
      setError((requestError as { detail?: string })?.detail || t("annual_leave.action_error"));
    } finally {
      setBusy(false);
    }
  };

  const handleOpenPeriod = async () => {
    setBusy(true);
    setError("");
    try {
      await annualLeaveService.openPeriod(workspaceSlug, openYear, defaultDayMinutes);
      await load();
    } catch (requestError) {
      setError((requestError as { detail?: string })?.detail || t("annual_leave.period_error"));
    } finally {
      setBusy(false);
    }
  };

  const handleGrant = async () => {
    if (!grantMemberId) return;
    setBusy(true);
    setError("");
    try {
      const payload = {
        employee_id: grantMemberId,
        year,
        minutes: grantMinutes,
        reason: grantReason || t("annual_leave.initial_grant"),
      };
      if (grantAction === "adjust") await annualLeaveService.adjustBalance(workspaceSlug, payload);
      else await annualLeaveService.grantBalance(workspaceSlug, payload);
      setGrantReason("");
      await load();
    } catch (requestError) {
      setError((requestError as { detail?: string })?.detail || t("annual_leave.grant_error"));
    } finally {
      setBusy(false);
    }
  };

  const handleAssignManager = async () => {
    if (!managerId || !managedEmployeeId) return;
    setBusy(true);
    setError("");
    try {
      await annualLeaveService.createManagerAssignment(workspaceSlug, managerId, managedEmployeeId);
      setManagerId("");
      setManagedEmployeeId("");
      await load();
    } catch (requestError) {
      setError((requestError as { detail?: string })?.detail || t("annual_leave.assignment_error"));
    } finally {
      setBusy(false);
    }
  };

  const dayMinutes = overview?.day_minutes_snapshot || 480;
  const canManage = isAdmin || assignments.length > 0;
  const ownRequests = requests.filter((leaveRequest) => leaveRequest.employee?.id === currentUser?.id);
  const pendingRequests = requests.filter(
    (leaveRequest) => leaveRequest.status === "pending" && leaveRequest.employee?.id !== currentUser?.id
  );
  const renderRequest = (leaveRequest: (typeof requests)[number]) => {
    const isOwn = leaveRequest.employee?.id === currentUser?.id;
    return (
      <div key={leaveRequest.id} className="rounded border border-subtle p-3">
        <div className="flex items-center justify-between gap-2">
          <span className="text-body-sm font-medium text-primary">
            {leaveRequest.employee?.display_name || leaveRequest.employee?.email}
          </span>
          <span className="text-body-xs text-tertiary uppercase">{leaveRequest.status}</span>
        </div>
        <p className="text-body-xs mt-1 text-tertiary">
          {formatMinutes(leaveRequest.total_minutes, dayMinutes)} ·{" "}
          {leaveRequest.days?.map((day) => day.local_date).join(", ")}
        </p>
        <div className="mt-2 flex gap-2">
          {leaveRequest.status === "pending" && !isOwn && (
            <>
              <Button
                variant="primary"
                size="sm"
                stretch="auto"
                label={t("annual_leave.approve")}
                onClick={() => handleAction(leaveRequest.id, "approve")}
                disabled={busy}
              />
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                label={t("annual_leave.reject")}
                onClick={() => handleAction(leaveRequest.id, "reject")}
                disabled={busy}
              />
            </>
          )}
          {(leaveRequest.status === "pending" || leaveRequest.status === "approved") && isOwn && (
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              label={t("annual_leave.cancel")}
              onClick={() => handleAction(leaveRequest.id, "cancel")}
              disabled={busy}
            />
          )}
        </div>
      </div>
    );
  };

  return (
    <>
      <PageHead title={t("annual_leave.page_title")} />
      <div className="relative h-full w-full overflow-y-auto p-6">
        <div className="mx-auto flex max-w-6xl flex-col gap-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-heading-lg font-semibold text-primary">{t("annual_leave.title")}</h1>
              <p className="text-body-sm text-tertiary">{t("annual_leave.description")}</p>
            </div>
            <label className="text-body-sm flex items-center gap-2 text-secondary">
              {t("annual_leave.year")}
              <select
                className="bg-primary rounded border border-subtle px-3 py-2 text-primary"
                value={year}
                onChange={(event) => setYear(Number(event.target.value))}
              >
                {yearOptions.map((option) => (
                  <option key={option} value={option}>
                    {option}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {error && (
            <div className="border-red-300 bg-red-50 text-body-sm text-red-700 rounded border px-4 py-3">{error}</div>
          )}

          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            {[
              [t("annual_leave.granted"), overview?.granted_minutes || 0],
              [t("annual_leave.used"), overview?.used_minutes || 0],
              [t("annual_leave.remaining"), overview?.remaining_minutes || 0],
              [t("annual_leave.pending"), overview?.pending_minutes || 0],
            ].map(([label, minutes]) => (
              <div key={String(label)} className="bg-primary rounded-lg border border-subtle p-4">
                <p className="text-body-xs text-tertiary">{label}</p>
                <p className="text-heading-md mt-1 font-semibold text-primary">
                  {formatMinutes(Number(minutes), dayMinutes)}
                </p>
              </div>
            ))}
            <div className="bg-primary rounded-lg border border-subtle p-4">
              <p className="text-body-xs text-tertiary">{t("annual_leave.period")}</p>
              <p className="text-heading-md mt-1 font-semibold text-primary">
                {overview?.period?.status || t("annual_leave.not_open")}
              </p>
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <section className="bg-primary rounded-lg border border-subtle p-5">
              <h2 className="text-heading-sm font-semibold text-primary">{t("annual_leave.submit_request")}</h2>
              <div className="mt-4 flex flex-col gap-3">
                {days.map((day) => (
                  <div key={day.id} className="grid gap-2 md:grid-cols-[1fr_140px_120px_auto]">
                    <label className="text-body-xs flex flex-col gap-1 text-tertiary">
                      {t("annual_leave.date")}
                      <input
                        className="bg-primary rounded border border-subtle px-3 py-2 text-primary"
                        type="date"
                        value={day.date}
                        onChange={(event) => updateDay(day.id, { date: event.target.value })}
                      />
                    </label>
                    <label className="text-body-xs flex flex-col gap-1 text-tertiary">
                      {t("annual_leave.unit")}
                      <select
                        className="bg-primary rounded border border-subtle px-3 py-2 text-primary"
                        value={day.unit}
                        onChange={(event) => updateDay(day.id, { unit: event.target.value as LeaveDayForm["unit"] })}
                      >
                        <option value="full_day">{t("annual_leave.full_day")}</option>
                        <option value="half_day">{t("annual_leave.half_day")}</option>
                        <option value="hours">{t("annual_leave.hours")}</option>
                      </select>
                    </label>
                    <label className="text-body-xs flex flex-col gap-1 text-tertiary">
                      {t("annual_leave.minutes")}
                      <input
                        className="bg-primary rounded border border-subtle px-3 py-2 text-primary disabled:opacity-50"
                        type="number"
                        min={30}
                        step={30}
                        disabled={day.unit !== "hours"}
                        value={day.minutes || ""}
                        onChange={(event) => updateDay(day.id, { minutes: Number(event.target.value) })}
                      />
                    </label>
                    <button
                      className="text-body-sm hover:bg-subtle self-end rounded px-2 py-2 text-tertiary disabled:opacity-40"
                      type="button"
                      disabled={days.length === 1}
                      onClick={() => setDays((currentDays) => currentDays.filter((item) => item.id !== day.id))}
                    >
                      ×
                    </button>
                  </div>
                ))}
                <button
                  className="text-body-sm text-accent self-start font-medium hover:underline"
                  type="button"
                  onClick={() =>
                    setDays((currentDays) => [
                      ...currentDays,
                      { id: Date.now(), date: "", unit: "hours", minutes: 480 },
                    ])
                  }
                >
                  {t("annual_leave.add_day")}
                </button>
                {preview && (
                  <div className="bg-subtle text-body-sm rounded px-3 py-2 text-secondary">
                    {t("annual_leave.preview_total")}: {formatMinutes(preview.total_minutes, dayMinutes)}
                  </div>
                )}
                <div className="flex gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    stretch="auto"
                    label={t("annual_leave.preview")}
                    onClick={handlePreview}
                    disabled={busy}
                  />
                  <Button
                    variant="primary"
                    size="sm"
                    stretch="auto"
                    label={t("annual_leave.submit")}
                    onClick={handleSubmit}
                    disabled={busy}
                  />
                </div>
              </div>
            </section>

            <section className="bg-primary rounded-lg border border-subtle p-5">
              <h2 className="text-heading-sm font-semibold text-primary">{t("annual_leave.my_requests")}</h2>
              <div className="mt-4 flex flex-col gap-3">
                {ownRequests.length === 0 && (
                  <p className="text-body-sm text-tertiary">{t("annual_leave.no_requests")}</p>
                )}
                {ownRequests.map(renderRequest)}
              </div>
              {pendingRequests.length > 0 && (
                <div className="mt-6 border-t border-subtle pt-5">
                  <h3 className="text-body-sm font-medium text-primary">{t("annual_leave.pending_approvals")}</h3>
                  <div className="mt-3 flex flex-col gap-3">{pendingRequests.map(renderRequest)}</div>
                </div>
              )}
            </section>
          </div>

          <section className="bg-primary rounded-lg border border-subtle p-5">
            <h2 className="text-heading-sm font-semibold text-primary">{t("annual_leave.history")}</h2>
            <div className="mt-4 flex flex-col gap-2">
              {ledger.length === 0 && <p className="text-body-sm text-tertiary">{t("annual_leave.no_history")}</p>}
              {ledger.map((entry) => (
                <div
                  key={entry.id}
                  className="text-body-sm flex items-center justify-between rounded border border-subtle px-3 py-2"
                >
                  <span className="text-secondary capitalize">{entry.entry_type}</span>
                  <span className={entry.minutes_delta < 0 ? "text-red-600" : "text-green-600"}>
                    {entry.minutes_delta > 0 ? "+" : ""}
                    {formatMinutes(Math.abs(entry.minutes_delta), dayMinutes)}
                  </span>
                </div>
              ))}
            </div>
          </section>

          {canManage && (
            <section className="bg-primary rounded-lg border border-subtle p-5">
              <h2 className="text-heading-sm font-semibold text-primary">{t("annual_leave.management")}</h2>
              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <div className="rounded border border-subtle p-4">
                  <h3 className="text-body-sm font-medium text-primary">{t("annual_leave.open_period")}</h3>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <input
                      className="bg-primary rounded border border-subtle px-3 py-2 text-primary"
                      type="number"
                      value={openYear}
                      onChange={(event) => setOpenYear(Number(event.target.value))}
                      aria-label={t("annual_leave.year")}
                    />
                    <input
                      className="bg-primary rounded border border-subtle px-3 py-2 text-primary"
                      type="number"
                      min={30}
                      step={30}
                      value={defaultDayMinutes}
                      onChange={(event) => setDefaultDayMinutes(Number(event.target.value))}
                      aria-label={t("annual_leave.default_day_minutes")}
                    />
                    <Button
                      variant="primary"
                      size="sm"
                      stretch="auto"
                      label={t("annual_leave.open")}
                      onClick={handleOpenPeriod}
                      disabled={busy}
                    />
                  </div>
                </div>
                <div className="rounded border border-subtle p-4">
                  <h3 className="text-body-sm font-medium text-primary">{t("annual_leave.balance_change")}</h3>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <select
                      className="bg-primary rounded border border-subtle px-3 py-2 text-primary"
                      value={grantAction}
                      onChange={(event) => setGrantAction(event.target.value as "grant" | "adjust")}
                      aria-label={t("annual_leave.balance_change")}
                    >
                      <option value="grant">{t("annual_leave.grant")}</option>
                      <option value="adjust">{t("annual_leave.adjust")}</option>
                    </select>
                    <select
                      className="bg-primary min-w-48 rounded border border-subtle px-3 py-2 text-primary"
                      value={grantMemberId}
                      onChange={(event) => setGrantMemberId(event.target.value)}
                      aria-label={t("annual_leave.employee")}
                    >
                      <option value="">{t("annual_leave.employee")}</option>
                      {members.map((member) => (
                        <option key={member.id} value={member.id}>
                          {member.member.display_name}
                        </option>
                      ))}
                    </select>
                    <input
                      className="bg-primary rounded border border-subtle px-3 py-2 text-primary"
                      type="number"
                      min={grantAction === "adjust" ? -1440 : 30}
                      step={30}
                      value={grantMinutes}
                      onChange={(event) => setGrantMinutes(Number(event.target.value))}
                      aria-label={t("annual_leave.grant_minutes")}
                    />
                    <input
                      className="bg-primary min-w-48 rounded border border-subtle px-3 py-2 text-primary"
                      type="text"
                      value={grantReason}
                      onChange={(event) => setGrantReason(event.target.value)}
                      placeholder={t("annual_leave.reason")}
                      aria-label={t("annual_leave.reason")}
                    />
                    <Button
                      variant="primary"
                      size="sm"
                      stretch="auto"
                      label={t(`annual_leave.${grantAction}`)}
                      onClick={handleGrant}
                      disabled={busy || !grantMemberId || (grantAction === "adjust" && !grantReason.trim())}
                    />
                  </div>
                </div>
                {isAdmin && (
                  <div className="rounded border border-subtle p-4">
                    <h3 className="text-body-sm font-medium text-primary">{t("annual_leave.assign_manager")}</h3>
                    <div className="mt-3 flex flex-wrap gap-2">
                      <select
                        className="bg-primary min-w-48 rounded border border-subtle px-3 py-2 text-primary"
                        value={managerId}
                        onChange={(event) => setManagerId(event.target.value)}
                        aria-label={t("annual_leave.manager")}
                      >
                        <option value="">{t("annual_leave.manager")}</option>
                        {members.map((member) => (
                          <option key={member.id} value={member.id}>
                            {member.member.display_name}
                          </option>
                        ))}
                      </select>
                      <select
                        className="bg-primary min-w-48 rounded border border-subtle px-3 py-2 text-primary"
                        value={managedEmployeeId}
                        onChange={(event) => setManagedEmployeeId(event.target.value)}
                        aria-label={t("annual_leave.employee")}
                      >
                        <option value="">{t("annual_leave.employee")}</option>
                        {members.map((member) => (
                          <option key={member.id} value={member.id}>
                            {member.member.display_name}
                          </option>
                        ))}
                      </select>
                      <Button
                        variant="secondary"
                        size="sm"
                        stretch="auto"
                        label={t("annual_leave.assign")}
                        onClick={handleAssignManager}
                        disabled={busy || !managerId || !managedEmployeeId}
                      />
                    </div>
                  </div>
                )}
              </div>
            </section>
          )}
        </div>
      </div>
    </>
  );
}
