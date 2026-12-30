/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo } from "react";
import { observer } from "mobx-react";
import { useSearchParams } from "react-router";
import useSWR, { useSWRConfig } from "swr";
import { validate as isUuid } from "uuid";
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
import { AnnualLeaveService, pendingCountKey } from "@/services/annual-leave.service";
import type { Route } from "./+types/page";
import { RequestDetail } from "./detail";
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
  const selectYear = (year: number) => setQuery({ year: String(year), tab: query.get("tab") || "mine" });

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
        periods={periods}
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
  periods: IAnnualLeavePeriod[];
  admin: boolean;
  period: IAnnualLeavePeriod;
  scope: string;
  userId: string;
  workspaceSlug: string;
};

function LeaveDetails({ api, admin, period, periods, scope, userId, workspaceSlug }: DetailProps) {
  const { t } = useTranslation();
  const { year } = period;
  const [query, setQuery] = useSearchParams();
  const { mutate: invalidate } = useSWRConfig();
  const assignments = useSWR([scope, "assignments"], () => api.getManagerAssignments());
  const canManage = admin || !!assignments.data?.length;
  const managed = admin || assignments.data?.map(({ id }) => id);
  const desired = query.get("tab");
  const tab =
    desired && (desired === "history" || (canManage && ["approvals", "reviewed", "management"].includes(desired)))
      ? desired
      : "mine";
  const request = query.get("request");
  const open = (id: string) => setQuery({ year: String(year), tab, request: id });
  const close = () => setQuery({ year: String(year), tab }, { replace: true });
  const { data, error, mutate } = useSWR([scope, year], async () => {
    const [overview, history, ledger] = await Promise.all([
      api.getOverview(year),
      api.getRequests(year),
      api.getLedger(year),
    ]);
    return { overview, history, ledger };
  });
  const approvals = useSWR(
    canManage ? [scope, year, "approvals", managed] : null,
    () => api.getRequests(year, "approvals"),
    { refreshInterval: 30000 }
  );
  const reviewed = useSWR(canManage && tab === "reviewed" ? [scope, year, "reviewed", managed] : null, () =>
    api.getRequests(year, "history")
  );
  const pending = approvals.data?.filter((item) => item.employee.id !== userId && item.status === "pending");
  const refresh = async () => {
    await Promise.all([
      mutate(),
      assignments.mutate(),
      canManage && approvals.mutate(),
      invalidate(pendingCountKey(workspaceSlug, userId)),
      invalidate("WORKSPACE_UNREAD_NOTIFICATION_COUNT"),
      // Edits can move days between years. Clear inactive views too.
      invalidate(
        (key) =>
          Array.isArray(key) &&
          key[0] === scope &&
          typeof key[1] === "number" &&
          (key[1] !== year || key[2] === "reviewed" || (key[2] === "management" && tab !== "management")),
        undefined,
        { revalidate: true }
      ),
    ]);
  };
  if (assignments.error || !assignments.data)
    return <LoadingState error={assignments.error} retry={assignments.mutate} />;

  return (
    <>
      <Tabs
        variant="underline"
        value={tab}
        onValueChange={(value) => {
          if (typeof value === "string") setQuery({ year: String(year), tab: value }, { replace: true });
        }}
      >
        <div className="w-full border-b border-subtle">
          <TabsList aria-label={t("annual_leave.title")}>
            <Tab value="mine" label={t("annual_leave.my_leave")} />
            <Tab value="history" label={t("annual_leave.my_requests")} />
            {canManage && (
              <Tab
                value="approvals"
                label={`${t("annual_leave.pending_approvals")}${pending ? " (" + pending.length + ")" : ""}`}
              />
            )}
            {canManage && <Tab value="reviewed" label={t("annual_leave.approval_history")} />}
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
              periods={periods}
              period={period}
              overview={data.overview}
              ledger={data.ledger}
              refresh={refresh}
              open={open}
            />
          )}
        </TabsPanel>
        <TabsPanel value="history">
          {error || !data ? (
            <LoadingState error={error} retry={mutate} />
          ) : (
            <Requests
              api={api}
              refresh={refresh}
              admin={admin}
              view="history"
              requests={data.history.filter((item) => item.employee.id === userId)}
              open={open}
            />
          )}
        </TabsPanel>
        {canManage && (
          <>
            <TabsPanel value="approvals">
              {approvals.error || !pending ? (
                <LoadingState error={approvals.error} retry={approvals.mutate} />
              ) : (
                <Requests api={api} refresh={refresh} admin={admin} view="approvals" requests={pending} open={open} />
              )}
            </TabsPanel>
            <TabsPanel value="reviewed">
              {reviewed.error || !reviewed.data ? (
                <LoadingState error={reviewed.error} retry={reviewed.mutate} />
              ) : (
                <Requests
                  api={api}
                  refresh={refresh}
                  admin={admin}
                  view="reviewed"
                  requests={reviewed.data}
                  open={open}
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
      {request && isUuid(request) && (
        <RequestDetail
          key={request}
          requestId={request}
          periods={periods}
          api={api}
          scope={scope}
          admin={admin}
          canManage={canManage}
          userId={userId}
          close={close}
          refresh={refresh}
        />
      )}
    </>
  );
}
