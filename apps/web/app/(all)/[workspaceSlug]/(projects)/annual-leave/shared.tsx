/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import type { ReactNode } from "react";
import { Button } from "@makeplane/propel/components/button";
import { Table, TableBody, TableHead, TableHeader, TableRow } from "@makeplane/propel/components/table";
import { useTranslation } from "@plane/i18n";
import type { IUserLite } from "@plane/types";

export function userName(user: IUserLite | null) {
  return user?.display_name || [user?.first_name, user?.last_name].join(" ").trim() || user?.email || "—";
}

export function useLeaveFormat() {
  const { currentLocale } = useTranslation();
  const hours = new Intl.NumberFormat(currentLocale, { style: "unit", unit: "hour", unitDisplay: "short" });
  const days = new Intl.NumberFormat(currentLocale, {
    style: "unit",
    unit: "day",
    unitDisplay: "long",
    maximumFractionDigits: 2,
  });
  const dates = new Intl.DateTimeFormat(currentLocale, { dateStyle: "medium" });
  return {
    hours: (minutes: number) => hours.format(minutes / 60),
    days: (minutes: number, basis: number) => days.format(minutes / basis),
    date: (value: string) => dates.format(new Date(value.length === 10 ? value + "T00:00:00" : value)),
  };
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
