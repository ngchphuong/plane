/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import type { ReactNode } from "react";
import { Badge } from "@makeplane/propel/components/badge";
import { Button } from "@makeplane/propel/components/button";
import { Table, TableBody, TableHead, TableHeader, TableRow } from "@makeplane/propel/components/table";
import { useTranslation } from "@plane/i18n";
import type { IAnnualLeaveBreakdown, TAnnualLeaveRequestStatus, IUserLite } from "@plane/types";

export function userName(user: IUserLite | null) {
  const fullName = [user?.first_name, user?.last_name].filter(Boolean).join(" ").trim();
  return fullName || user?.display_name || user?.email || "—";
}

export function useLeaveFormat() {
  const { currentLocale } = useTranslation();
  const hours = new Intl.NumberFormat(currentLocale, { style: "unit", unit: "hour", unitDisplay: "short" });
  const minuteFormat = new Intl.NumberFormat(currentLocale, { style: "unit", unit: "minute", unitDisplay: "short" });
  const days = new Intl.NumberFormat(currentLocale, {
    style: "unit",
    unit: "day",
    unitDisplay: "long",
    maximumFractionDigits: 2,
  });
  const dates = new Intl.DateTimeFormat(currentLocale, { dateStyle: "medium" });
  const timestamps = new Intl.DateTimeFormat(currentLocale, { dateStyle: "medium", timeStyle: "short" });
  const duration = (total: number, basis?: number) => {
    const absolute = Math.abs(total);
    const wholeDays = basis ? Math.floor(absolute / basis) : 0;
    const rest = basis ? absolute % basis : absolute;
    return (
      (total < 0 ? "−" : "") +
      [
        wholeDays ? days.format(wholeDays) : "",
        rest >= 60 ? hours.format(Math.floor(rest / 60)) : "",
        rest % 60 || !absolute ? minuteFormat.format(rest % 60) : "",
      ]
        .filter(Boolean)
        .join(" ")
    );
  };
  return {
    duration,
    total: (rows: IAnnualLeaveBreakdown[], totalMinutes: number) => {
      const basis = rows[0]?.day_minutes_snapshot;
      const clock = duration(totalMinutes);
      if (!basis || totalMinutes < basis) return clock;
      const equivalent = rows.every((row) => row.day_minutes_snapshot === basis)
        ? duration(totalMinutes, basis)
        : rows.map((row) => duration(row.minutes, row.day_minutes_snapshot)).join(" + ");
      return `${equivalent} · ${clock}`;
    },
    timestamp: (value: string) => timestamps.format(new Date(value)),
    hours: (minutes: number) => hours.format(minutes / 60),
    days: (minutes: number, basis: number) => days.format(minutes / basis),
    date: (value: string) => dates.format(new Date(value.length === 10 ? value + "T00:00:00" : value)),
  };
}

const statusColors = { pending: "warning", approved: "success", rejected: "danger", cancelled: "grey" } as const;

export function RequestStatus({ status }: { status: TAnnualLeaveRequestStatus }) {
  const { t } = useTranslation();
  return <Badge variant={statusColors[status]} size="sm" label={t(`annual_leave.${status}`)} />;
}

export function BalanceImpact({
  rows,
  impact,
}: {
  rows: IAnnualLeaveBreakdown[];
  impact: "approval" | "change" | "unchanged" | "current";
}) {
  const { t } = useTranslation();
  const format = useLeaveFormat();
  return (
    <section className="space-y-2">
      <h3 className="text-body-sm-medium text-primary">{t("annual_leave.balance_impact")}</h3>
      {rows.map(({ year, minutes, day_minutes_snapshot: basis, remaining_minutes: before, after_minutes }) => {
        const after = impact === "unchanged" ? before : after_minutes;
        return (
          <div key={year} className="space-y-2 rounded-lg border border-subtle p-3 tabular-nums">
            <div className="flex flex-wrap justify-between gap-2 text-body-sm-medium text-primary">
              <span>
                {year} · {format.duration(minutes, basis)}
              </span>
              <span>
                {t("annual_leave.hours_per_day")} · {format.duration(basis)}
              </span>
            </div>
            <dl className="grid gap-2 sm:grid-cols-2">
              <div>
                <dt className="text-body-xs-regular text-tertiary">
                  {t(impact === "current" ? "annual_leave.remaining" : "annual_leave.before")}
                </dt>
                <dd>{format.duration(before, basis)}</dd>
              </div>
              {impact !== "current" && (
                <div>
                  <dt className="text-body-xs-regular text-tertiary">
                    {t(impact === "approval" ? "annual_leave.after_approval" : "annual_leave.after")}
                  </dt>
                  <dd className={after < 0 ? "text-danger-primary" : "text-primary"}>
                    {format.duration(after, basis)}
                    {after < 0 && ` · ${t("annual_leave.insufficient")}`}
                  </dd>
                </div>
              )}
            </dl>
          </div>
        );
      })}
    </section>
  );
}

export function useLeaveAction() {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("something_went_wrong_please_try_again"));
    } finally {
      setBusy(false);
    }
  }
  return {
    busy,
    run,
    clearError: () => setError(""),
    error: error && (
      <p role="alert" className="text-danger-primary">
        {error}
      </p>
    ),
  };
}

export function LoadingState({ error, retry }: { error: unknown; retry: () => void }) {
  const { t } = useTranslation();
  return error ? (
    <div role="alert" className="flex items-center gap-3 py-5 text-danger-primary">
      {error instanceof Error ? error.message : t("annual_leave.load_error")}
      <Button variant="secondary" size="sm" stretch="auto" label={t("common.retry")} onClick={retry} />
    </div>
  ) : (
    <p role="status" className="py-5 text-tertiary">
      {t("loading")}
    </p>
  );
}

export function LeaveTable({ headers, children }: { headers: string[]; children: ReactNode }) {
  return (
    <Table variant="table">
      <TableHeader>
        <TableRow>
          {headers.map((header) => (
            <TableHead key={header} label={header} />
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>{children}</TableBody>
    </Table>
  );
}
