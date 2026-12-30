/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { v4 as uuid } from "uuid";
import { Badge } from "@makeplane/propel/components/badge";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { InputField } from "@makeplane/propel/components/input-field";
import { SelectField } from "@makeplane/propel/components/select-field";
import { TableCell, TableRow } from "@makeplane/propel/components/table";
import { AddOutline, CloseOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import type {
  IAnnualLeaveLedgerEntry,
  IAnnualLeaveOverview,
  IAnnualLeavePeriod,
  IAnnualLeavePreview,
  IAnnualLeaveRequest,
  TAnnualLeaveRequestUnit,
} from "@plane/types";
import type { AnnualLeaveService } from "@/services/annual-leave.service";
import { LeaveTable, useLeaveAction, useLeaveFormat, userName } from "./shared";

type Props = { api: AnnualLeaveService; refresh: () => Promise<void> };
type MyLeaveProps = Props & {
  period: IAnnualLeavePeriod;
  overview: IAnnualLeaveOverview;
  ledger: IAnnualLeaveLedgerEntry[];
};

export function MyLeave({ api, period, overview, ledger, refresh }: MyLeaveProps) {
  const { t } = useTranslation();
  const format = useLeaveFormat();
  const basis = overview.day_minutes_snapshot || period.default_day_minutes;
  return (
    <div className="space-y-7 pt-3">
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-subtle bg-layer-3 md:grid-cols-4">
        {(["remaining", "granted", "used", "pending"] as const).map((field) => {
          const minutes = overview[`${field}_minutes`];
          return (
            <div key={field} className="space-y-1 bg-surface-1 px-4 py-4">
              <dt className="text-body-xs-medium text-secondary">{t(`annual_leave.${field}`)}</dt>
              <dd
                className={
                  field === "remaining"
                    ? "text-xl font-semibold text-accent-primary"
                    : "text-xl font-semibold text-primary"
                }
              >
                {format.days(minutes, basis)}
              </dd>
              <dd className="text-body-xs-regular text-tertiary">{format.hours(minutes)}</dd>
            </div>
          );
        })}
      </dl>
      {period.status === "open" &&
        (overview.has_grant ? (
          <RequestForm api={api} refresh={refresh} />
        ) : (
          <p className="rounded-lg bg-layer-1 p-4">{t("annual_leave.grant_needed")}</p>
        ))}
      <section>
        <h2 className="text-base mb-3 font-semibold text-primary">{t("annual_leave.history")}</h2>
        {ledger.length === 0 && <p className="text-tertiary">{t("annual_leave.no_history")}</p>}
        <ul className="divide-y divide-subtle">
          {ledger.map((entry) => (
            <li key={entry.id} className="flex items-center justify-between gap-4 py-3">
              <div className="min-w-0">
                <p className="text-body-sm-medium text-primary">{t(`annual_leave.entries.${entry.entry_type}`)}</p>
                <p className="text-body-xs-regular break-words text-tertiary">
                  {[format.date(entry.created_at), userName(entry.actor), entry.reason].filter(Boolean).join(" · ")}
                </p>
              </div>
              <span className="shrink-0 font-medium text-primary tabular-nums">
                {entry.minutes_delta > 0 && "+"}
                {format.hours(entry.minutes_delta)}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

type Day = { id: string; date: string; unit: TAnnualLeaveRequestUnit; hours: string };
const newDay = (): Day => ({ id: uuid(), date: "", unit: "full_day", hours: "" });

function RequestForm({ api, refresh }: Props) {
  const { t } = useTranslation();
  const format = useLeaveFormat();
  const { run, busy, error, clearError } = useLeaveAction();
  const [days, setDays] = useState(() => [newDay()]);
  const [preview, setPreview] = useState<IAnnualLeavePreview | null>(null);
  const [sent, setSent] = useState(false);
  const complete = days.every((day) => day.date && (day.unit !== "hours" || Number(day.hours) > 0));

  function changeDays(next: Day[]) {
    clearError();
    setDays(next);
    setPreview(null);
    setSent(false);
  }
  function update(day: Day, patch: Partial<Day>) {
    changeDays(days.map((row) => (row.id === day.id ? { ...row, ...patch } : row)));
  }
  const payload = days.map(({ date, unit, hours }) =>
    unit === "hours" ? { date, unit, hours: Number(hours) } : { date, unit }
  );

  return (
    <section className="rounded-lg border border-subtle p-4 sm:p-5">
      <h2 className="text-base font-semibold text-primary">{t("annual_leave.submit_request")}</h2>
      <p className="mt-1 mb-4 text-body-xs-regular text-secondary">{t("annual_leave.request_hint")}</p>
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (!complete) return;
          void run(async () => {
            setPreview(null);
            await api.createRequest(payload);
            changeDays([newDay()]);
            setSent(true);
            await refresh();
          });
        }}
      >
        {days.map((day) => (
          <div className="flex flex-wrap items-end gap-3" key={day.id}>
            <div className="min-w-36 flex-1">
              <InputField
                type="date"
                size="xl"
                orientation="vertical"
                label={t("annual_leave.leave_date")}
                required
                disabled={busy}
                value={day.date}
                onChange={(event) => update(day, { date: event.target.value })}
              />
            </div>
            <SelectField<TAnnualLeaveRequestUnit>
              size="xl"
              width="fit"
              label={t("annual_leave.unit")}
              value={day.unit}
              disabled={busy}
              onValueChange={(unit) => {
                if (unit) update(day, { unit });
              }}
              options={(["full_day", "half_day", "hours"] as const).map((unit) => ({
                value: unit,
                label: t(`annual_leave.${unit}`),
              }))}
            />
            {day.unit === "hours" && (
              <div className="w-24">
                <InputField
                  type="number"
                  size="xl"
                  orientation="vertical"
                  required
                  label={t("annual_leave.hours")}
                  value={day.hours}
                  min={0.5}
                  max={24}
                  step={0.5}
                  disabled={busy}
                  onChange={(event) => update(day, { hours: event.target.value })}
                />
              </div>
            )}
            {days.length > 1 && (
              <IconButton
                aria-label={t("annual_leave.remove_day")}
                icon={<Icon icon={CloseOutline} />}
                size="md"
                variant="ghost"
                disabled={busy}
                onClick={() => changeDays(days.filter((item) => item.id !== day.id))}
              />
            )}
          </div>
        ))}
        <Button
          size="sm"
          stretch="auto"
          variant="ghost"
          label={t("annual_leave.add_day")}
          icon={<Icon icon={AddOutline} />}
          disabled={busy}
          onClick={() => changeDays([...days, newDay()])}
        />
        {preview && (
          <div role="status" className="space-y-1.5 rounded-lg bg-layer-1 p-3 tabular-nums">
            {preview.days.map((row) => (
              <div className="flex justify-between gap-4" key={row.date}>
                <span>
                  {format.date(row.date)} · {t(`annual_leave.${row.unit}`)}
                </span>
                {format.hours(row.minutes)}
              </div>
            ))}
            {preview.breakdown_by_year.length > 1 &&
              preview.breakdown_by_year.map((row) => (
                <div key={row.year} className="flex justify-between gap-4 font-medium">
                  <span>{row.year}</span>
                  {format.hours(row.minutes)}
                </div>
              ))}
            <div className="flex justify-between gap-4 border-t border-subtle pt-2 font-semibold text-primary">
              <span>{t("annual_leave.preview_total")}</span>
              {format.hours(preview.total_minutes)}
            </div>
          </div>
        )}
        {error}
        {sent && <p role="status">{t("annual_leave.submitted")}</p>}
        <div className="flex flex-wrap justify-end gap-2">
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
            label={t("annual_leave.submit")}
            disabled={busy || !complete}
          />
        </div>
      </form>
    </section>
  );
}

const statusColors = { pending: "warning", approved: "success", rejected: "danger", cancelled: "grey" } as const;

export function Requests({
  api,
  requests,
  approvals = false,
  refresh,
}: Props & { requests: IAnnualLeaveRequest[]; approvals?: boolean }) {
  const { t } = useTranslation();
  const format = useLeaveFormat();
  const { busy, run, error } = useLeaveAction();

  const act = (id: string, action: "approve" | "reject" | "cancel") => {
    if (action === "cancel" && !window.confirm(t("annual_leave.cancel_confirm"))) return;
    void run(async () => {
      await api.requestAction(id, action);
      await refresh();
    });
  };
  if (requests.length === 0)
    return (
      <p className="py-8 text-center text-tertiary">
        {t(approvals ? "annual_leave.no_approvals" : "annual_leave.no_requests")}
      </p>
    );
  return (
    <div className="space-y-3 pt-3">
      {error}
      <LeaveTable
        headers={[
          ...(approvals ? [t("annual_leave.employee")] : []),
          t("annual_leave.submitted_on"),
          t("annual_leave.leave_date"),
          t("annual_leave.unit"),
          ...(!approvals ? [t("common.status"), t("annual_leave.reviewer")] : []),
          t("annual_leave.actions"),
        ]}
      >
        {requests.map((request) => (
          <TableRow key={request.id}>
            {approvals && <TableCell>{userName(request.employee)}</TableCell>}
            <TableCell>{format.date(request.created_at)}</TableCell>
            <TableCell>
              {request.days.map((day) => (
                <p key={day.id}>
                  {format.date(day.local_date)} · {format.hours(day.minutes)}
                </p>
              ))}
            </TableCell>
            <TableCell>{format.hours(request.total_minutes)}</TableCell>
            {!approvals && (
              <>
                <TableCell>
                  <Badge variant={statusColors[request.status]} size="sm" label={t(`annual_leave.${request.status}`)} />
                </TableCell>
                <TableCell>{userName(request.decided_by)}</TableCell>
              </>
            )}
            <TableCell>
              {approvals ? (
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    stretch="auto"
                    variant="primary"
                    label={t("annual_leave.approve")}
                    disabled={busy}
                    onClick={() => act(request.id, "approve")}
                  />
                  <Button
                    size="sm"
                    stretch="auto"
                    variant="secondary"
                    label={t("annual_leave.reject")}
                    disabled={busy}
                    onClick={() => act(request.id, "reject")}
                  />
                </div>
              ) : (
                (request.status === "pending" || request.status === "approved") && (
                  <Button
                    size="sm"
                    stretch="auto"
                    variant="secondary"
                    label={t("annual_leave.cancel_request")}
                    disabled={busy}
                    onClick={() => act(request.id, "cancel")}
                  />
                )
              )}
            </TableCell>
          </TableRow>
        ))}
      </LeaveTable>
    </div>
  );
}
