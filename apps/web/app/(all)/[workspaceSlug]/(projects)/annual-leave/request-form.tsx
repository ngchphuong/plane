/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import { Button } from "@makeplane/propel/components/button";
import { InputField } from "@makeplane/propel/components/input-field";
import { TextAreaField } from "@makeplane/propel/components/text-area-field";
import { useTranslation } from "@plane/i18n";
import type { IAnnualLeavePeriod, IAnnualLeavePreview, IAnnualLeaveRequest } from "@plane/types";
import type { AnnualLeaveService } from "@/services/annual-leave.service";
import { BalanceImpact, useLeaveAction, useLeaveFormat } from "./shared";

type WindowPayload = {
  from_date: string;
  from_time: string;
  to_date: string;
  to_time: string;
  reason: string;
  updated_at?: string;
};

type Props = {
  api: AnnualLeaveService;
  periods: IAnnualLeavePeriod[];
  refresh: () => Promise<void>;
  request?: IAnnualLeaveRequest;
  stopEditing?: () => void;
};

type WindowFields = {
  from_date?: string;
  from_time?: string;
  to_date?: string;
  to_time?: string;
  segments?: Array<{ date?: string; local_date?: string; from_time?: string; to_time?: string; minutes?: number }>;
};

const EMPTY_REQUEST = { days: [], reason: "" } as unknown as IAnnualLeaveRequest;
const asWindow = (request?: IAnnualLeaveRequest) => (request ?? EMPTY_REQUEST) as IAnnualLeaveRequest & WindowFields;
const periodTime = (periods: IAnnualLeavePeriod[], year: number, field: string, fallback: string) =>
  String(
    (periods.find((period) => period.year === year) as unknown as Record<string, unknown> | undefined)?.[field] ??
      fallback
  );

function firstDate(request?: IAnnualLeaveRequest) {
  const item = asWindow(request);
  return item.from_date ?? item.days[0]?.local_date ?? "";
}

function lastDate(request?: IAnnualLeaveRequest) {
  const item = asWindow(request);
  return item.to_date ?? item.days.at(-1)?.local_date ?? firstDate(request);
}

function minutesOf(value: string) {
  const [hours, minutes] = value.split(":").map(Number);
  return Number.isInteger(hours) && Number.isInteger(minutes) ? hours * 60 + minutes : NaN;
}

function addDays(date: string, amount: number) {
  const result = new Date(`${date}T00:00:00Z`);
  result.setUTCDate(result.getUTCDate() + amount);
  return result.toISOString().slice(0, 10);
}

function rangeDays(from: string, to: string) {
  const dates: string[] = [];
  for (let date = from; date <= to && dates.length <= 366; date = addDays(date, 1)) dates.push(date);
  return dates;
}

function estimateMinutes(
  fromDate: string,
  fromTime: string,
  toDate: string,
  toTime: string,
  periods: IAnnualLeavePeriod[]
) {
  if (!fromDate || !toDate || !fromTime || !toTime || fromDate > toDate || (fromDate === toDate && fromTime >= toTime))
    return 0;
  let total = 0;
  for (const date of rangeDays(fromDate, toDate)) {
    const year = Number(date.slice(0, 4));
    const period = periods.find((item) => item.year === year);
    if (!period || period.status === "closed") continue;
    const day = new Date(`${date}T00:00:00Z`).getUTCDay();
    const weekday = (day + 6) % 7;
    if (!period.working_days.includes(weekday) || period.holidays.some((holiday) => holiday.date === date)) continue;
    const start = date === fromDate ? minutesOf(fromTime) : minutesOf(periodTime(periods, year, "work_start", "08:00"));
    const end = date === toDate ? minutesOf(toTime) : minutesOf(periodTime(periods, year, "work_end", "17:00"));
    if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) continue;
    let minutes = end - start;
    const lunchStart = minutesOf(periodTime(periods, year, "lunch_start", "12:00"));
    const lunchEnd = minutesOf(periodTime(periods, year, "lunch_end", "13:00"));
    if (Number.isFinite(lunchStart) && Number.isFinite(lunchEnd))
      minutes -= Math.max(0, Math.min(end, lunchEnd) - Math.max(start, lunchStart));
    total += Math.max(0, minutes);
  }
  return total;
}

function requestPayload(payload: WindowPayload) {
  return payload;
}

export function RequestForm({ api, periods, refresh, request, stopEditing }: Props) {
  const { t } = useTranslation();
  const format = useLeaveFormat();
  const { busy, error, run, clearError } = useLeaveAction();
  const original = asWindow(request);
  const year = Number((original.from_date ?? firstDate(request)).slice(0, 4));
  const [fromDate, setFromDate] = useState(firstDate(request));
  const [fromTime, setFromTime] = useState(
    original.from_time ?? periodTime(periods, year || new Date().getFullYear(), "work_start", "08:00")
  );
  const [toDate, setToDate] = useState(lastDate(request));
  const [toTime, setToTime] = useState(
    original.to_time ?? periodTime(periods, Number((lastDate(request) || "").slice(0, 4)) || year, "work_end", "17:00")
  );
  const [reason, setReason] = useState(request?.reason ?? "");
  const [preview, setPreview] = useState<IAnnualLeavePreview | null>(null);
  const [sent, setSent] = useState(false);
  const estimated = useMemo(
    () => estimateMinutes(fromDate, fromTime, toDate, toTime, periods),
    [fromDate, fromTime, toDate, toTime, periods]
  );
  const invalid =
    !fromDate || !toDate || !fromTime || !toTime || fromDate > toDate || (fromDate === toDate && fromTime >= toTime);
  const canSubmit = !invalid && !!reason.trim() && !preview?.breakdown_by_year.some((row) => row.after_minutes < 0);

  const update = (setter: (value: string) => void, value: string) => {
    setter(value);
    setPreview(null);
    setSent(false);
    clearError();
  };
  const payload = requestPayload({
    from_date: fromDate,
    from_time: fromTime,
    to_date: toDate,
    to_time: toTime,
    reason: reason.trim(),
    ...(request ? { updated_at: request.updated_at } : {}),
  });

  async function previewRequest() {
    await run(async () => {
      const result = await (api.previewRequest as unknown as (value: WindowPayload) => Promise<IAnnualLeavePreview>)(
        payload
      );
      setPreview(result);
    });
  }

  return (
    <form
      className="space-y-5 rounded-lg border border-subtle p-4 sm:p-5"
      onSubmit={(event) => {
        event.preventDefault();
        if (!canSubmit) return;
        void run(async () => {
          if (request) {
            await (api.updateRequest as unknown as (id: string, value: WindowPayload) => Promise<IAnnualLeaveRequest>)(
              request.id,
              payload
            );
            stopEditing?.();
          } else {
            await (api.createRequest as unknown as (value: WindowPayload) => Promise<IAnnualLeaveRequest>)(payload);
            setSent(true);
            setReason("");
          }
          setPreview(null);
          await refresh();
        });
      }}
    >
      <div>
        <h2 className="text-base font-semibold text-primary">
          {t(request ? "annual_leave.edit_request" : "annual_leave.submit_request")}
        </h2>
        <p className="mt-1 text-body-xs-regular text-secondary">{t("annual_leave.request_hint")}</p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <InputField
          type="date"
          size="xl"
          orientation="vertical"
          label={t("annual_leave.from")}
          required
          disabled={busy}
          value={fromDate}
          onChange={(event) => update(setFromDate, event.target.value)}
        />
        <InputField
          type="time"
          size="xl"
          orientation="vertical"
          label={t("annual_leave.from_time")}
          required
          disabled={busy}
          value={fromTime}
          onChange={(event) => update(setFromTime, event.target.value)}
        />
        <InputField
          type="date"
          size="xl"
          orientation="vertical"
          label={t("annual_leave.to")}
          required
          disabled={busy}
          value={toDate}
          onChange={(event) => update(setToDate, event.target.value)}
        />
        <InputField
          type="time"
          size="xl"
          orientation="vertical"
          label={t("annual_leave.to_time")}
          required
          disabled={busy}
          value={toTime}
          onChange={(event) => update(setToTime, event.target.value)}
        />
      </div>
      {invalid && (
        <p role="alert" className="text-danger-primary">
          {t("annual_leave.invalid_window")}
        </p>
      )}
      <div className="rounded-lg bg-layer-1 p-3">
        <p className="text-body-sm-medium text-primary">{t("annual_leave.computed_duration")}</p>
        <p className="mt-1 text-secondary tabular-nums">{format.duration(estimated)}</p>
        <p className="mt-1 text-body-xs-regular text-tertiary">{t("annual_leave.schedule_hint")}</p>
      </div>
      <TextAreaField
        size="xl"
        label={t("annual_leave.reason")}
        required
        rows={3}
        maxLength={500}
        disabled={busy}
        value={reason}
        onChange={(event) => update(setReason, event.target.value)}
      />
      {preview && <BalanceImpact rows={preview.breakdown_by_year} impact="approval" />}
      {error}
      {sent && <p role="status">{t("annual_leave.submitted")}</p>}
      <div className="flex flex-wrap justify-end gap-2">
        {stopEditing && (
          <Button size="md" stretch="auto" variant="ghost" label={t("cancel")} disabled={busy} onClick={stopEditing} />
        )}
        <Button
          size="md"
          stretch="auto"
          variant="secondary"
          label={t("annual_leave.preview")}
          disabled={busy || invalid}
          onClick={previewRequest}
        />
        <Button
          size="md"
          stretch="auto"
          variant="primary"
          type="submit"
          label={t(request ? "save_changes" : "annual_leave.submit")}
          disabled={busy || !canSubmit}
        />
      </div>
    </form>
  );
}
