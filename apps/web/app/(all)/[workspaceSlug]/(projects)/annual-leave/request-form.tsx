/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { sortBy } from "lodash-es";
import { v4 as uuid } from "uuid";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { InputField } from "@makeplane/propel/components/input-field";
import { SelectField } from "@makeplane/propel/components/select-field";
import { TextAreaField } from "@makeplane/propel/components/text-area-field";
import { AddOutline, CalendarOutline, CloseOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import type {
  IAnnualLeavePeriod,
  IAnnualLeavePreview,
  IAnnualLeaveRequest,
  TAnnualLeaveRequestUnit,
} from "@plane/types";
import type { AnnualLeaveService } from "@/services/annual-leave.service";
import { BalanceImpact, useLeaveAction, useLeaveFormat } from "./shared";

type Day = { id: string; date: string; unit: TAnnualLeaveRequestUnit; count: string; hours: string; minutes: string };
const newDay = (date = "", unit: TAnnualLeaveRequestUnit = "full_day", minutes = 60): Day => ({
  id: uuid(),
  date,
  unit,
  count: "1",
  hours: String(Math.floor(minutes / 60)),
  minutes: String(minutes % 60),
});

type Props = {
  api: AnnualLeaveService;
  periods: IAnnualLeavePeriod[];
  refresh: () => Promise<void>;
  request?: IAnnualLeaveRequest;
  stopEditing?: () => void;
};

// Leave dates are calendar values. UTC arithmetic keeps successive dates independent of DST.
function workingEnd(from: string, count: number, periods: IAnnualLeavePeriod[]) {
  const date = new Date(from);
  let remaining = count;
  for (let offset = 0; offset < 366; offset++, date.setUTCDate(date.getUTCDate() + 1)) {
    const period = periods.find((item) => item.year === date.getUTCFullYear());
    const iso = date.toISOString().slice(0, 10);
    if (!period || period.status === "closed") return iso;
    if (!period.working_days.includes((date.getUTCDay() + 6) % 7) || period.holidays.some((item) => item.date === iso))
      continue;
    remaining--;
    if (remaining === 0) return iso;
  }
}

export function RequestForm({ api, periods, refresh, request, stopEditing }: Props) {
  const { t } = useTranslation();
  const format = useLeaveFormat();
  const { busy, error, run, clearError } = useLeaveAction();
  const [days, setDays] = useState(
    () =>
      request?.days.map((day) => newDay(day.local_date, day.unit, day.unit === "hours" ? day.minutes : 60)) ?? [
        newDay(),
      ]
  );
  const [reason, setReason] = useState(request?.reason ?? "");
  const [preview, setPreview] = useState<IAnnualLeavePreview | null>(null);
  const [sent, setSent] = useState(false);
  const [range, setRange] = useState<{ from: string; to: string; source?: string } | null>(null);
  const span = range?.from && range.to ? (Date.parse(range.to) - Date.parse(range.from)) / 86400000 : null;
  const invalidRange = span !== null && (span < 0 || span >= 366);
  const dates = days.map((day) => day.date).filter(Boolean);
  const duplicate = new Set(dates).size !== dates.length;
  const invalidTime = days.some((day) => {
    if (day.unit !== "hours") return false;
    const h = Number(day.hours),
      m = Number(day.minutes);
    return (
      !day.hours ||
      !day.minutes ||
      !Number.isInteger(h) ||
      !Number.isInteger(m) ||
      h < 0 ||
      m < 0 ||
      m > 59 ||
      h * 60 + m < 1 ||
      h * 60 + m > 1440
    );
  });
  const hasRange = days.some((day) => day.unit === "full_day" && Number(day.count) !== 1);
  const complete = !range && !hasRange && dates.length === days.length && !duplicate && !invalidTime;
  const canSubmit = complete && !!reason.trim() && !preview?.breakdown_by_year.some((row) => row.after_minutes < 0);
  const payload = days.map(({ date, unit, hours, minutes }) =>
    unit === "hours" ? { date, unit, minutes: Number(hours) * 60 + Number(minutes) } : { date, unit }
  );

  function changeDays(next: Day[]) {
    setDays(next);
    setPreview(null);
    setSent(false);
    clearError();
  }
  function update(day: Day, patch: Partial<Day>) {
    changeDays(days.map((row) => (row.id === day.id ? { ...row, ...patch } : row)));
  }
  function addRange(from: string, to?: string, source?: string) {
    void run(async () => {
      if (!to) throw new Error(t("annual_leave.range_error"));
      const result = await api.previewRequest([{ date: from, end_date: to, unit: "full_day" }]);
      const retained = days.filter((day) => day.id !== source && day.date);
      const existing = new Set(retained.map((day) => day.date));
      const added = result.days.filter((day) => !existing.has(day.date)).map((day) => newDay(day.date));
      if (!added.length) throw new Error(t("annual_leave.skipped_dates"));
      changeDays(sortBy([...retained, ...added], "date"));
      setRange(null);
    });
  }

  return (
    <form
      className="space-y-4 rounded-lg border border-subtle p-4 sm:p-5"
      onSubmit={(event) => {
        event.preventDefault();
        if (!canSubmit) return;
        void run(async () => {
          if (request) {
            await api.updateRequest(request.id, payload, reason.trim(), request.updated_at);
            stopEditing?.();
          } else {
            await api.createRequest(payload, reason.trim());
            changeDays([newDay()]);
            setReason("");
            setSent(true);
          }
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
      <div className="max-h-96 space-y-3 overflow-y-auto p-1">
        {days.map((day) => (
          <div className="flex flex-wrap items-end gap-3" key={day.id}>
            <div className="min-w-36 flex-1">
              <InputField
                type="date"
                size="xl"
                orientation="vertical"
                label={t("annual_leave.leave_date")}
                required
                disabled={busy || range?.source === day.id}
                value={day.date}
                onChange={(event) => update(day, { date: event.target.value })}
              />
            </div>
            <SelectField<TAnnualLeaveRequestUnit | "custom">
              size="xl"
              width="fit"
              label={t("annual_leave.unit")}
              value={range?.source === day.id ? "custom" : day.unit}
              disabled={busy}
              onValueChange={(unit) => {
                if (!unit) return;
                if (unit === "custom") {
                  changeDays(days);
                  setRange({ source: day.id, from: day.date, to: "" });
                } else {
                  if (range?.source === day.id) setRange(null);
                  update(day, { unit, count: "1" });
                }
              }}
              options={(["full_day", "half_day", "hours", "custom"] as const).map((unit) => ({
                value: unit,
                label: t(`annual_leave.${unit}`),
              }))}
            />
            {range?.source !== day.id && day.unit === "full_day" && (
              <>
                <div className="w-20">
                  <InputField
                    type="number"
                    size="xl"
                    orientation="vertical"
                    min={1}
                    max={366}
                    step={1}
                    required
                    label={t("annual_leave.days")}
                    value={day.count}
                    disabled={busy || !!range}
                    onChange={(event) => update(day, { count: event.target.value })}
                  />
                </div>
                {Number(day.count) !== 1 && (
                  <Button
                    size="md"
                    stretch="auto"
                    variant="secondary"
                    label={t("annual_leave.add_range")}
                    disabled={
                      busy ||
                      !!range ||
                      !day.date ||
                      !Number.isInteger(Number(day.count)) ||
                      Number(day.count) < 2 ||
                      Number(day.count) > 366
                    }
                    onClick={() => addRange(day.date, workingEnd(day.date, Number(day.count), periods), day.id)}
                  />
                )}
              </>
            )}
            {range?.source !== day.id &&
              day.unit === "hours" &&
              (["hours", "minutes"] as const).map((field) => (
                <div className="w-20" key={field}>
                  <InputField
                    type="number"
                    size="xl"
                    orientation="vertical"
                    required
                    label={t(`annual_leave.${field}`)}
                    value={day[field]}
                    min={0}
                    max={field === "hours" ? 24 : 59}
                    step={1}
                    disabled={busy}
                    onChange={(event) => update(day, { [field]: event.target.value })}
                  />
                </div>
              ))}
            {days.length > 1 && (
              <IconButton
                aria-label={t("annual_leave.remove_day")}
                icon={<Icon icon={CloseOutline} />}
                size="md"
                variant="ghost"
                disabled={busy || !!range}
                onClick={() => changeDays(days.filter((item) => item.id !== day.id))}
              />
            )}
          </div>
        ))}
      </div>
      {duplicate && (
        <p role="alert" className="text-danger-primary">
          {t("annual_leave.duplicate_date")}
        </p>
      )}
      {invalidTime && (
        <p role="alert" className="text-danger-primary">
          {t("annual_leave.invalid_duration")}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          stretch="auto"
          variant="ghost"
          label={t("annual_leave.add_day")}
          icon={<Icon icon={AddOutline} />}
          disabled={busy || !!range}
          onClick={() => changeDays([...days, newDay()])}
        />
        <Button
          size="sm"
          stretch="auto"
          variant="secondary"
          label={t("annual_leave.custom")}
          icon={<Icon icon={CalendarOutline} />}
          aria-expanded={!!range}
          disabled={busy}
          onClick={() => {
            changeDays(days);
            setRange(range ? null : { from: "", to: "" });
          }}
        />
      </div>
      {range && (
        <div className="space-y-2 rounded-lg bg-layer-1 p-3">
          <div className="flex flex-wrap items-end gap-3">
            {(["from", "to"] as const).map((field) => (
              <div key={field} className="min-w-36 flex-1">
                <InputField
                  type="date"
                  size="xl"
                  orientation="vertical"
                  required
                  label={t(`annual_leave.${field}`)}
                  disabled={busy}
                  value={range[field]}
                  onChange={(event) => {
                    clearError();
                    setRange({ ...range, [field]: event.target.value });
                  }}
                />
              </div>
            ))}
            <Button
              size="md"
              stretch="auto"
              variant="secondary"
              label={t("annual_leave.add_range")}
              disabled={busy || span === null || invalidRange}
              onClick={() => addRange(range.from, range.to, range.source)}
            />
            <Button
              size="md"
              stretch="auto"
              variant="ghost"
              label={t("cancel")}
              disabled={busy}
              onClick={() => {
                setRange(null);
                clearError();
              }}
            />
          </div>
          {invalidRange ? (
            <p role="alert" className="text-danger-primary">
              {t("annual_leave.range_error")}
            </p>
          ) : (
            <p className="text-body-xs-regular text-secondary">{t("annual_leave.range_hint")}</p>
          )}
        </div>
      )}
      <TextAreaField
        size="xl"
        label={t("annual_leave.reason")}
        required
        rows={2}
        maxLength={500}
        disabled={busy}
        value={reason}
        onChange={(event) => {
          setReason(event.target.value);
          setSent(false);
          clearError();
        }}
      />
      {preview && (
        <div role="status" className="space-y-3">
          <div className="space-y-2 rounded-lg bg-layer-1 p-3 tabular-nums">
            <div className="max-h-56 space-y-1.5 overflow-y-auto">
              {preview.days.map((row) => (
                <div className="flex flex-wrap justify-between gap-2" key={row.date}>
                  <span>
                    {format.date(row.date)} · {t(`annual_leave.${row.unit}`)}
                  </span>
                  {format.duration(row.minutes)}
                </div>
              ))}
            </div>
            <div className="flex flex-wrap justify-between gap-2 border-t border-subtle pt-2 font-semibold text-primary">
              <span>{t("annual_leave.preview_total")}</span>
              <span>{format.total(preview.breakdown_by_year, preview.total_minutes)}</span>
            </div>
          </div>
          <BalanceImpact rows={preview.breakdown_by_year} impact="approval" />
        </div>
      )}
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
          disabled={busy || !complete}
          onClick={() =>
            run(async () => {
              setPreview(null);
              setPreview(await api.previewRequest(payload));
            })
          }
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
