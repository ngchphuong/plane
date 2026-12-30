/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { Badge } from "@makeplane/propel/components/badge";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { Icon } from "@makeplane/propel/components/icon";
import { InputField } from "@makeplane/propel/components/input-field";
import { TableCell, TableRow } from "@makeplane/propel/components/table";
import { AddOutline, CalendarOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import type { IAnnualLeavePeriod } from "@plane/types";
import type { AnnualLeaveService } from "@/services/annual-leave.service";
import { LeaveTable, useLeaveAction, useLeaveFormat } from "./shared";

type Props = {
  api: AnnualLeaveService;
  periods: IAnnualLeavePeriod[];
  timezone: string;
  selectYear: (year: number) => void;
  refresh: () => Promise<unknown>;
};

function clockMinutes(value: string) {
  const [hour, minute] = value.split(":").map(Number);
  return Number.isInteger(hour) && Number.isInteger(minute) ? hour * 60 + minute : NaN;
}

export function Periods({ api, periods, timezone, selectYear, refresh }: Props) {
  const { t } = useTranslation();
  const format = useLeaveFormat();
  const [editing, setEditing] = useState<IAnnualLeavePeriod | "new" | null>(null);
  const { busy, error, run } = useLeaveAction();
  const create = (
    <Button
      variant="primary"
      size="md"
      stretch="auto"
      label={t("annual_leave.create_period")}
      icon={<Icon icon={AddOutline} />}
      onClick={() => setEditing("new")}
      disabled={busy}
    />
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-xl font-semibold">{t("annual_leave.periods")}</h1>
          {periods.length > 0 && <p className="text-secondary">{t("annual_leave.periods_hint")}</p>}
        </div>
        {periods.length > 0 && create}
      </div>
      {error}
      {periods.length === 0 ? (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-subtle px-6 py-16 text-center">
          <CalendarOutline aria-hidden className="size-8 text-tertiary" />
          <h2 className="text-base font-semibold">{t("annual_leave.no_periods")}</h2>
          <p className="mb-2 max-w-sm text-secondary">{t("annual_leave.create_hint")}</p>
          {create}
        </div>
      ) : (
        <LeaveTable
          headers={[
            t("name"),
            t("annual_leave.year"),
            t("annual_leave.hours_per_day"),
            t("common.default"),
            t("annual_leave.actions"),
          ]}
        >
          {periods.map((period) => (
            <TableRow key={period.id}>
              <TableCell startIcon={<Icon icon={CalendarOutline} />}>
                <span className="inline-block max-w-72 align-middle font-medium break-words whitespace-normal">
                  {period.name}
                </span>
                {period.status === "closed" && <Badge variant="grey" size="sm" label={t("annual_leave.closed")} />}
              </TableCell>
              <TableCell>{period.year}</TableCell>
              <TableCell>{format.hours(period.default_day_minutes)}</TableCell>
              <TableCell>
                <Checkbox
                  aria-label={t("annual_leave.default_for", { name: period.name })}
                  checked={period.is_default}
                  disabled={busy || period.is_default || period.status === "closed"}
                  onCheckedChange={() =>
                    run(async () => {
                      await api.updatePeriod(period.id, { is_default: true });
                      await refresh();
                    })
                  }
                />
              </TableCell>
              <TableCell>
                <div className="flex gap-1">
                  <Button
                    size="sm"
                    stretch="auto"
                    variant="secondary"
                    label={t("common.view")}
                    onClick={() => selectYear(period.year)}
                  />
                  <Button
                    size="sm"
                    stretch="auto"
                    variant="ghost"
                    label={t("edit")}
                    onClick={() => setEditing(period)}
                    disabled={busy}
                  />
                </div>
              </TableCell>
            </TableRow>
          ))}
        </LeaveTable>
      )}
      {editing && (
        <PeriodDialog
          api={api}
          periods={periods}
          timezone={timezone}
          refresh={refresh}
          period={editing === "new" ? undefined : editing}
          close={() => setEditing(null)}
        />
      )}
    </div>
  );
}

function PeriodDialog({
  api,
  periods,
  period,
  timezone,
  refresh,
  close,
}: Omit<Props, "selectYear"> & { period?: IAnnualLeavePeriod; close: () => void }) {
  const { t } = useTranslation();
  const { busy, run, error } = useLeaveAction();
  const [year, setYear] = useState(() => {
    let candidate = Number(new Intl.DateTimeFormat("en", { timeZone: timezone, year: "numeric" }).format(new Date()));
    while (periods.some((item) => item.year === candidate)) candidate++;
    return String(period?.year ?? candidate);
  });
  const [name, setName] = useState(period?.name);
  const [workStart, setWorkStart] = useState(period?.work_start ?? "08:00");
  const [lunchStart, setLunchStart] = useState(period?.lunch_start ?? "12:00");
  const [lunchEnd, setLunchEnd] = useState(period?.lunch_end ?? "13:00");
  const [workEnd, setWorkEnd] = useState(period?.work_end ?? "17:00");
  const [isDefault, setDefault] = useState(period?.is_default ?? periods.length === 0);
  const start = clockMinutes(workStart);
  const end = clockMinutes(workEnd);
  const pauseStart = clockMinutes(lunchStart);
  const pauseEnd = clockMinutes(lunchEnd);
  const computedMinutes =
    Number.isFinite(start) && Number.isFinite(end) && end > start
      ? Math.max(
          0,
          end -
            start -
            (Number.isFinite(pauseStart) && Number.isFinite(pauseEnd)
              ? Math.max(0, Math.min(end, pauseEnd) - Math.max(start, pauseStart))
              : 0)
        )
      : 0;
  const computedHours = computedMinutes / 60;
  const periodName = name ?? `${t("annual_leave.title")} ${year}`;

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) close();
      }}
    >
      <DialogContent size="xs">
        <form
          className="flex min-h-0 flex-1 flex-col"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              const data = {
                name: periodName.trim(),
                default_day_hours: computedHours,
                work_start: workStart,
                lunch_start: lunchStart,
                lunch_end: lunchEnd,
                work_end: workEnd,
              };
              if (period)
                await api.updatePeriod(
                  period.id,
                  isDefault && !period.is_default ? { ...data, is_default: true } : data
                );
              else await api.openPeriod({ ...data, year: Number(year), is_default: isDefault });
              await refresh();
              close();
            });
          }}
        >
          <DialogMain>
            <DialogHeader>
              <DialogHeading>
                <DialogTitle>{t(period ? "annual_leave.edit_period" : "annual_leave.create_period")}</DialogTitle>
              </DialogHeading>
            </DialogHeader>
            <DialogBody>
              <div className="space-y-4">
                <InputField
                  size="xl"
                  orientation="vertical"
                  label={t("name")}
                  required
                  value={periodName}
                  onChange={(event) => setName(event.target.value)}
                  maxLength={120}
                />
                <div className="grid grid-cols-2 gap-3">
                  <InputField
                    size="xl"
                    orientation="vertical"
                    label={t("annual_leave.year")}
                    required
                    type="number"
                    min={2000}
                    max={9999}
                    value={year}
                    disabled={!!period}
                    onChange={(event) => setYear(event.target.value)}
                  />
                  <InputField
                    size="xl"
                    orientation="vertical"
                    label={t("annual_leave.hours_per_day")}
                    type="number"
                    readOnly
                    value={computedHours ? String(computedHours) : ""}
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  {(
                    [
                      ["work_start", workStart, setWorkStart],
                      ["lunch_start", lunchStart, setLunchStart],
                      ["lunch_end", lunchEnd, setLunchEnd],
                      ["work_end", workEnd, setWorkEnd],
                    ] as const
                  ).map(([field, value, setter]) => (
                    <InputField
                      key={field}
                      size="xl"
                      orientation="vertical"
                      type="time"
                      required
                      label={t("annual_leave." + field)}
                      value={value}
                      onChange={(event) => setter(event.target.value)}
                    />
                  ))}
                </div>
                <p className="text-body-xs-regular text-secondary">{t("annual_leave.schedule_hint")}</p>
                {period && <p className="text-body-xs-regular text-secondary">{t("annual_leave.conversion_hint")}</p>}
                <Checkbox
                  checked={isDefault}
                  onCheckedChange={setDefault}
                  label={t("annual_leave.set_default")}
                  disabled={periods.length === 0 || period?.is_default || period?.status === "closed"}
                />
                {error}
              </div>
            </DialogBody>
          </DialogMain>
          <DialogActions>
            <Button size="sm" stretch="auto" variant="secondary" label={t("cancel")} disabled={busy} onClick={close} />
            <Button
              size="sm"
              stretch="auto"
              variant="primary"
              type="submit"
              loading={busy}
              disabled={!periodName.trim() || !year || !computedMinutes}
              label={t(period ? "save_changes" : "common.create")}
            />
          </DialogActions>
        </form>
      </DialogContent>
    </Dialog>
  );
}
