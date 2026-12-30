/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Button } from "@makeplane/propel/components/button";
import { TableCell, TableRow } from "@makeplane/propel/components/table";
import { useTranslation } from "@plane/i18n";
import type {
  IAnnualLeaveLedgerEntry,
  IAnnualLeaveOverview,
  IAnnualLeavePeriod,
  IAnnualLeaveRequest,
} from "@plane/types";
import type { AnnualLeaveService } from "@/services/annual-leave.service";
import { RequestForm } from "./request-form";
import { LeaveTable, RequestStatus, useLeaveAction, useLeaveFormat, userName } from "./shared";

type Props = { open: (id: string) => void; api: AnnualLeaveService; refresh: () => Promise<void> };
type MyLeaveProps = Props & {
  period: IAnnualLeavePeriod;
  periods: IAnnualLeavePeriod[];
  overview: IAnnualLeaveOverview;
  ledger: IAnnualLeaveLedgerEntry[];
};

export function MyLeave({ api, period, periods, overview, ledger, refresh, open }: MyLeaveProps) {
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
              <dd className="text-body-xs-regular text-tertiary">{format.duration(minutes)}</dd>
            </div>
          );
        })}
      </dl>
      {period.status === "open" &&
        (overview.has_grant ? (
          <RequestForm api={api} periods={periods} refresh={refresh} />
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
                {entry.request ? (
                  <Button
                    size="sm"
                    stretch="auto"
                    variant="ghost"
                    label={t(`annual_leave.entries.${entry.entry_type}`)}
                    onClick={() => {
                      if (entry.request) open(entry.request);
                    }}
                  />
                ) : (
                  <p className="text-body-sm-medium text-primary">{t(`annual_leave.entries.${entry.entry_type}`)}</p>
                )}
                <p className="text-body-xs-regular break-words text-tertiary">
                  {[format.date(entry.created_at), userName(entry.actor), entry.reason].filter(Boolean).join(" · ")}
                </p>
              </div>
              <span className="shrink-0 font-medium text-primary tabular-nums">
                {entry.minutes_delta > 0 && "+"}
                {format.duration(entry.minutes_delta)}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

type ListProps = {
  api: AnnualLeaveService;
  refresh: () => Promise<void>;
  admin: boolean;
  requests: IAnnualLeaveRequest[];
  view: "history" | "approvals" | "reviewed";
  open: (id: string) => void;
};

export function Requests({ requests, view, open, api, refresh, admin }: ListProps) {
  const { t } = useTranslation();
  const format = useLeaveFormat();
  const { busy, error, run } = useLeaveAction();
  const empty = {
    history: "annual_leave.no_requests",
    approvals: "annual_leave.no_approvals",
    reviewed: "annual_leave.no_reviews",
  } as const;
  if (!requests.length) return <p className="py-8 text-center text-tertiary">{t(empty[view])}</p>;
  return (
    <div className="space-y-3 pt-3">
      {error}
      <LeaveTable
        headers={[
          ...(view !== "history" ? [t("annual_leave.employee")] : []),
          t("annual_leave.submitted_on"),
          t("annual_leave.leave_date"),
          t("annual_leave.unit"),
          ...(view !== "approvals" ? [t("common.status"), t("annual_leave.reviewer")] : []),
          t("annual_leave.actions"),
        ]}
      >
        {requests.map((request) => {
          const item = request as IAnnualLeaveRequest &
            Partial<{ from_date: string; from_time: string; to_date: string; to_time: string }>;
          const dates = request.days.map((day) => day.local_date);
          const leaveWindow = item.from_date
            ? item.from_date +
              (item.from_time ? " " + item.from_time : "") +
              " – " +
              (item.to_date ?? item.from_date) +
              (item.to_time ? " " + item.to_time : "")
            : dates
                .slice(0, 2)
                .map((date) => format.date(date))
                .join(" · ");
          return (
            <TableRow key={request.id} interactive onClick={() => open(request.id)}>
              {view !== "history" && <TableCell>{userName(request.employee)}</TableCell>}
              <TableCell>{format.date(request.created_at)}</TableCell>
              <TableCell>
                <p>{leaveWindow}</p>
                {dates.length > 2 && <p className="text-tertiary">+{dates.length - 2}</p>}
              </TableCell>
              <TableCell>{format.duration(request.total_minutes)}</TableCell>
              {view !== "approvals" && (
                <>
                  <TableCell>
                    <RequestStatus status={request.status} />
                  </TableCell>
                  <TableCell>{userName(request.decided_by)}</TableCell>
                </>
              )}
              <TableCell>
                <div className="flex flex-wrap gap-1">
                  {view === "approvals" && request.status === "pending" && (
                    <>
                      <Button
                        size="sm"
                        stretch="auto"
                        variant="primary"
                        label={t("annual_leave.approve")}
                        disabled={busy}
                        onClick={(event) => {
                          event.stopPropagation();
                          if (!window.confirm(t("annual_leave.confirm_approve"))) return;
                          void run(async () => {
                            await api.requestAction(request.id, "approve", "", request.updated_at);
                            await refresh();
                          });
                        }}
                      />
                      <Button
                        size="sm"
                        stretch="auto"
                        variant="secondary"
                        label={t("annual_leave.reject")}
                        disabled={busy}
                        onClick={(event) => {
                          event.stopPropagation();
                          const reason = window.prompt(t("annual_leave.reason"), "");
                          if (reason === null || (!admin && !reason.trim())) return;
                          void run(async () => {
                            await api.requestAction(request.id, "reject", reason, request.updated_at);
                            await refresh();
                          });
                        }}
                      />
                      {admin && (
                        <Button
                          size="sm"
                          stretch="auto"
                          variant="secondary"
                          label={t("annual_leave.cancel_request")}
                          disabled={busy}
                          onClick={(event) => {
                            event.stopPropagation();
                            const reason = window.prompt(t("annual_leave.reason"), "");
                            if (reason === null) return;
                            void run(async () => {
                              await api.requestAction(request.id, "cancel", reason, request.updated_at);
                              await refresh();
                            });
                          }}
                        />
                      )}
                    </>
                  )}
                  <Button
                    size="sm"
                    stretch="auto"
                    variant="secondary"
                    label={t("common.view")}
                    aria-label={t("annual_leave.request_details")}
                    disabled={busy}
                    onClick={(event) => {
                      event.stopPropagation();
                      open(request.id);
                    }}
                  />
                </div>
              </TableCell>
            </TableRow>
          );
        })}
      </LeaveTable>
    </div>
  );
}
