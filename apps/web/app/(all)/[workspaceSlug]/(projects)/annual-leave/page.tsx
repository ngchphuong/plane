/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo } from "react";
import { observer } from "mobx-react";
import { useSearchParams } from "react-router";
import useSWR from "swr";
import { Badge } from "@makeplane/propel/components/badge";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { SelectField } from "@makeplane/propel/components/select-field";
import { Tab, Tabs, TabsList, TabsPanel } from "@makeplane/propel/components/tabs";
import { ArrowLeftOutline } from "@makeplane/propel/icons";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import type { IAnnualLeavePeriod } from "@plane/types";
import { useWorkspace } from "@/hooks/store/use-workspace";
import { useUser, useUserPermissions } from "@/hooks/store/user";
import { AnnualLeaveService } from "@/services/annual-leave.service";
import type { Route } from "./+types/page";
import { Management } from "./management";
import { Periods } from "./periods";
import { MyLeave, Requests } from "./requests";
import { LoadingState } from "./shared";

export default observer(function AnnualLeavePage({ params: { workspaceSlug } }: Route.ComponentProps) {
  const { t } = useTranslation();
  const { data: user } = useUser();
  const { currentWorkspace } = useWorkspace();
  const { allowPermissions } = useUserPermissions();
  const admin = allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.WORKSPACE, workspaceSlug);
  const api = useMemo(() => new AnnualLeaveService(workspaceSlug), [workspaceSlug]);
  const [query, setQuery] = useSearchParams();
  const scope = `annual-leave:${workspaceSlug}:${user?.id}:${admin}`;
  const { data: periods, error, mutate } = useSWR(user ? [scope, "periods"] : null, () => api.getPeriods());

  if (error || !periods || !user) return <LoadingState error={error} retry={mutate} />;
  const period =
    periods.find((item) => String(item.year) === query.get("year")) ??
    (!admin && periods.find((item) => item.is_default));
  const selectYear = (year: number) => setQuery({ year: String(year) });

  if (!period && admin) {
    return (
      <Periods
        key={scope}
        api={api}
        periods={periods}
        timezone={currentWorkspace?.timezone ?? "UTC"}
        selectYear={selectYear}
        refresh={mutate}
      />
    );
  }
  if (!period) {
    return (
      <div className="space-y-2 py-12 text-center">
        <h1 className="text-xl font-semibold">{t("annual_leave.no_periods")}</h1>
        <p className="text-secondary">{t("annual_leave.member_hint")}</p>
      </div>
    );
  }
  return (
    <div className="space-y-5">
      {admin && (
        <Button
          size="sm"
          stretch="auto"
          variant="ghost"
          icon={<Icon icon={ArrowLeftOutline} />}
          label={t("annual_leave.back")}
          onClick={() => setQuery({})}
        />
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h1 className="text-xl font-semibold break-words">{period.name}</h1>
          {period.status === "closed" && <Badge variant="grey" size="sm" label={t("annual_leave.closed")} />}
        </div>
        <SelectField<number>
          size="lg"
          width="fit"
          aria-label={t("annual_leave.year")}
          value={period.year}
          options={periods.map(({ year }) => ({ value: year, label: String(year) }))}
          onValueChange={(year) => {
            if (year) selectYear(year);
          }}
        />
      </div>
      <LeaveDetails
        key={scope}
        api={api}
        admin={admin}
        period={period}
        scope={scope}
        userId={user.id}
        workspaceSlug={workspaceSlug}
      />
    </div>
  );
});

type DetailProps = {
  api: AnnualLeaveService;
  admin: boolean;
  period: IAnnualLeavePeriod;
  scope: string;
  userId: string;
  workspaceSlug: string;
};

function LeaveDetails({ api, admin, period, scope, userId, workspaceSlug }: DetailProps) {
  const { t } = useTranslation();
  const { year } = period;
  const assignments = useSWR([scope, "assignments"], () => api.getManagerAssignments());
  const canManage = admin || !!assignments.data?.length;
  const { data, error, mutate } = useSWR([scope, year], async () => {
    const [overview, history, ledger] = await Promise.all([
      api.getOverview(year),
      api.getRequests(year),
      api.getLedger(year),
    ]);
    return { overview, history, ledger };
  });
  const approvals = useSWR(
    canManage ? [scope, year, "approvals", admin || assignments.data?.map(({ id }) => id)] : null,
    () => api.getRequests(year, "approvals")
  );
  const refresh = async () => {
    await Promise.all([mutate(), assignments.mutate(), canManage && approvals.mutate()]);
  };
  if (assignments.error || !assignments.data)
    return <LoadingState error={assignments.error} retry={assignments.mutate} />;

  return (
    <Tabs key={String(canManage)} variant="underline" defaultValue="mine">
      <div className="w-full border-b border-subtle">
        <TabsList aria-label={t("annual_leave.title")}>
          <Tab value="mine" label={t("annual_leave.my_leave")} />
          <Tab value="history" label={t("annual_leave.my_requests")} />
          {canManage && <Tab value="approvals" label={t("annual_leave.pending_approvals")} />}
          {canManage && <Tab value="management" label={t("annual_leave.management")} />}
        </TabsList>
      </div>
      <TabsPanel value="mine">
        {error || !data ? (
          <LoadingState error={error} retry={mutate} />
        ) : (
          <MyLeave
            key={year}
            api={api}
            period={period}
            overview={data.overview}
            ledger={data.ledger}
            refresh={refresh}
          />
        )}
      </TabsPanel>
      <TabsPanel value="history">
        {error || !data ? (
          <LoadingState error={error} retry={mutate} />
        ) : (
          <Requests
            key={year}
            api={api}
            requests={data.history.filter((item) => item.employee.id === userId)}
            refresh={refresh}
          />
        )}
      </TabsPanel>
      {canManage && (
        <>
          <TabsPanel value="approvals">
            {approvals.error || !approvals.data ? (
              <LoadingState error={approvals.error} retry={approvals.mutate} />
            ) : (
              <Requests
                key={year}
                api={api}
                approvals
                requests={approvals.data.filter((item) => item.employee.id !== userId && item.status === "pending")}
                refresh={refresh}
              />
            )}
          </TabsPanel>
          <TabsPanel value="management">
            <Management
              key={year}
              api={api}
              period={period}
              admin={admin}
              scope={scope}
              workspaceSlug={workspaceSlug}
              assignments={assignments.data}
              refresh={refresh}
            />
          </TabsPanel>
        </>
      )}
    </Tabs>
  );
}
