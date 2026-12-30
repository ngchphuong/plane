/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import useSWR, { useSWRConfig } from "swr";
import { v4 as uuid } from "uuid";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import { ComboboxField } from "@makeplane/propel/components/combobox-field";
import { InputField } from "@makeplane/propel/components/input-field";
import { SelectField } from "@makeplane/propel/components/select-field";
import { TableCell, TableRow } from "@makeplane/propel/components/table";
import { useTranslation } from "@plane/i18n";
import { EUserWorkspaceRoles } from "@plane/types";
import type {
  IAnnualLeaveBalance,
  IAnnualLeaveManagerAssignment,
  IAnnualLeavePeriod,
  IWorkspaceMember,
} from "@plane/types";
import type { AnnualLeaveService } from "@/services/annual-leave.service";
import { WorkspaceService } from "@/services/workspace.service";
import { LeaveTable, LoadingState, useLeaveAction, useLeaveFormat, userName } from "./shared";

type Props = {
  api: AnnualLeaveService;
  period: IAnnualLeavePeriod;
  admin: boolean;
  scope: string;
  workspaceSlug: string;
  assignments: IAnnualLeaveManagerAssignment[];
  refresh: () => Promise<void>;
};

export function Management({ api, period, admin, scope, workspaceSlug, assignments, refresh }: Props) {
  const { t } = useTranslation();
  const format = useLeaveFormat();
  const { data, error, mutate } = useSWR([scope, period.year, "management", assignments.map(({ id }) => id)], () =>
    Promise.all([new WorkspaceService().fetchWorkspaceMembers(workspaceSlug), api.getBalances(period.year)])
  );
  if (error || !data) return <LoadingState error={error} retry={mutate} />;
  const [workspaceMembers, balances] = data;
  const members = workspaceMembers.filter(
    ({ member, role, is_active }) =>
      is_active !== false &&
      !member.is_bot &&
      (role === EUserWorkspaceRoles.ADMIN || role === EUserWorkspaceRoles.MEMBER) &&
      (admin || assignments.some(({ employee }) => employee.id === member.id))
  );
  const reload = async () => {
    await Promise.all([mutate(), refresh()]);
  };

  return (
    <div className="space-y-7 pt-3">
      {period.status === "open" && (
        <BalanceForm members={members} balances={balances} api={api} period={period} refresh={reload} />
      )}
      <section>
        <h2 className="text-base mb-3 font-semibold">{t("annual_leave.balances")}</h2>
        {balances.length === 0 ? (
          <p className="text-tertiary">{t("annual_leave.no_balances")}</p>
        ) : (
          <LeaveTable
            headers={[
              t("annual_leave.employee"),
              t("annual_leave.granted"),
              t("annual_leave.used"),
              t("annual_leave.remaining"),
              t("annual_leave.hours_per_day"),
            ]}
          >
            {balances.map((balance) => (
              <TableRow key={balance.id}>
                <TableCell>{userName(balance.employee)}</TableCell>
                <TableCell>{format.days(balance.granted_minutes, balance.day_minutes_snapshot)}</TableCell>
                <TableCell>{format.days(balance.used_minutes, balance.day_minutes_snapshot)}</TableCell>
                <TableCell>{format.days(balance.remaining_minutes, balance.day_minutes_snapshot)}</TableCell>
                <TableCell>{format.hours(balance.day_minutes_snapshot)}</TableCell>
              </TableRow>
            ))}
          </LeaveTable>
        )}
      </section>
      {admin && <Assignments members={members} assignments={assignments} api={api} refresh={refresh} />}
      {admin && period.status === "open" && <LeaveCalendar api={api} period={period} scope={scope} />}
    </div>
  );
}

function holidayRows(period: IAnnualLeavePeriod) {
  return period.holidays.map((item) => ({ ...item, id: item.date }));
}

function LeaveCalendar({ api, period, scope }: Pick<Props, "api" | "period" | "scope">) {
  const { t, currentLocale } = useTranslation();
  const { mutate } = useSWRConfig();
  const { busy, error, run } = useLeaveAction();
  const [workingDays, setWorkingDays] = useState(period.working_days);
  const [holidays, setHolidays] = useState(() => holidayRows(period));
  const [saved, setSaved] = useState(false);
  const weekdays = new Intl.DateTimeFormat(currentLocale, { weekday: "long" });
  const dates = holidays.map(({ date }) => date).filter(Boolean);
  const duplicate = new Set(dates).size !== dates.length;
  const valid = workingDays.length && !duplicate && holidays.every(({ date, name }) => date && name.trim());

  return (
    <form
      className="space-y-5 rounded-lg border border-subtle p-4 sm:p-5"
      onChange={() => setSaved(false)}
      onSubmit={(event) => {
        event.preventDefault();
        if (!valid) return;
        void run(async () => {
          const updated = await api.updatePeriod(period.id, {
            working_days: workingDays,
            holidays: holidays.map(({ date, name }) => ({ date, name })),
          });
          setHolidays(holidayRows(updated));
          setWorkingDays(updated.working_days);
          await mutate([scope, "periods"]);
          setSaved(true);
        });
      }}
    >
      <fieldset disabled={busy} className="space-y-3">
        <legend className="text-base font-semibold">{t("annual_leave.working_days")}</legend>
        <p className="text-secondary">{t("annual_leave.calendar_hint", { year: period.year })}</p>
        <div className="flex flex-wrap gap-4">
          {Array.from({ length: 7 }, (_, day) => (
            <Checkbox
              key={day}
              label={weekdays.format(new Date(2024, 0, 1 + day))}
              checked={workingDays.includes(day)}
              onCheckedChange={(checked) => {
                setSaved(false);
                setWorkingDays(checked ? [...workingDays, day] : workingDays.filter((item) => item !== day));
              }}
            />
          ))}
        </div>
      </fieldset>
      <fieldset disabled={busy} className="space-y-3">
        <legend className="text-base font-semibold">{t("annual_leave.holidays")}</legend>
        {holidays.map(({ id, date, name }, index) => (
          <div className="flex flex-wrap items-end gap-3" key={id}>
            <InputField
              label={t("annual_leave.holiday_date")}
              orientation="vertical"
              size="xl"
              type="date"
              required
              min={`${period.year}-01-01`}
              max={`${period.year}-12-31`}
              value={date}
              onChange={(event) =>
                setHolidays(holidays.map((item, i) => (i === index ? { ...item, date: event.target.value } : item)))
              }
            />
            <div className="min-w-40 flex-1">
              <InputField
                label={t("annual_leave.holiday_name")}
                orientation="vertical"
                size="xl"
                maxLength={120}
                required
                value={name}
                onChange={(event) =>
                  setHolidays(holidays.map((item, i) => (i === index ? { ...item, name: event.target.value } : item)))
                }
              />
            </div>
            <Button
              type="button"
              label={t("remove")}
              variant="ghost"
              size="sm"
              stretch="auto"
              onClick={() => {
                setSaved(false);
                setHolidays(holidays.filter((_, i) => i !== index));
              }}
            />
          </div>
        ))}
        {duplicate && (
          <p role="alert" className="text-danger-primary">
            {t("annual_leave.duplicate_holiday")}
          </p>
        )}
        <Button
          type="button"
          size="sm"
          stretch="auto"
          variant="secondary"
          label={t("annual_leave.add_holiday")}
          onClick={() => {
            setSaved(false);
            setHolidays([...holidays, { id: uuid(), date: "", name: "" }]);
          }}
        />
      </fieldset>
      {error}
      <div className="flex items-center justify-end gap-3">
        {saved && <p role="status">{t("annual_leave.calendar_saved")}</p>}
        <Button
          type="submit"
          variant="primary"
          size="md"
          stretch="auto"
          label={t("annual_leave.save_calendar")}
          disabled={busy || !valid}
        />
      </div>
    </form>
  );
}

type FormProps = Pick<Props, "api" | "refresh"> & { members: IWorkspaceMember[] };

function MemberField({
  label,
  members,
  value,
  onChange,
  disabled,
}: {
  label: string;
  members: IWorkspaceMember[];
  value: string | null;
  onChange: (value: string | null) => void;
  disabled: boolean;
}) {
  const { t } = useTranslation();
  return (
    <ComboboxField
      size="xl"
      width="fit"
      label={label}
      items={members}
      getItemValue={(item) => item.id}
      getItemLabel={({ member }) => [userName(member), member.email].filter(Boolean).join(" · ")}
      value={value}
      onValueChange={onChange}
      disabled={disabled}
      placeholder={t("search")}
      empty={t("no_matching_members")}
      searchLabel={t("search")}
    />
  );
}

function BalanceForm({
  api,
  members,
  period,
  balances,
  refresh,
}: FormProps & { period: IAnnualLeavePeriod; balances: IAnnualLeaveBalance[] }) {
  const { t } = useTranslation();
  const format = useLeaveFormat();
  const { run, busy, error } = useLeaveAction();
  const [employee, setEmployee] = useState<string | null>(null);
  const [action, setAction] = useState<"grant" | "adjust">("grant");
  const [days, setDays] = useState("");
  const [reason, setReason] = useState("");
  const [key, setKey] = useState(() => uuid());
  const selected = members.find((item) => item.id === employee);
  const balance = balances.find((item) => item.employee.id === selected?.member.id);
  const basis =
    action === "grant" ? period.default_day_minutes : (balance?.day_minutes_snapshot ?? period.default_day_minutes);
  const valid = selected && Number(days) !== 0 && (action === "grant" ? Number(days) > 0 : !!reason.trim());

  return (
    <form
      className="space-y-4 rounded-lg border border-subtle p-4 sm:p-5"
      onSubmit={(event) => {
        event.preventDefault();
        if (!valid || !selected) return;
        void run(async () => {
          await api.changeBalance(action, {
            employee_id: selected.id,
            year: period.year,
            days: Number(days),
            reason: reason.trim(),
            idempotency_key: key,
          });
          setDays("");
          setReason("");
          setKey(uuid());
          await refresh();
        });
      }}
    >
      <h2 className="text-base font-semibold">{t("annual_leave.balance_change")}</h2>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,14rem),1fr))] gap-3 [&_button]:w-full">
        <MemberField
          label={t("annual_leave.employee")}
          members={members}
          value={employee}
          disabled={busy}
          onChange={(value) => {
            setEmployee(value);
            setKey(uuid());
          }}
        />
        <SelectField<"grant" | "adjust">
          label={t("annual_leave.actions")}
          size="xl"
          width="fit"
          value={action}
          disabled={busy}
          options={[
            { value: "grant", label: t("annual_leave.grant") },
            { value: "adjust", label: t("annual_leave.adjust") },
          ]}
          onValueChange={(value) => {
            if (value) {
              setAction(value);
              setKey(uuid());
            }
          }}
        />
        <InputField
          type="number"
          step="any"
          size="xl"
          orientation="vertical"
          label={t("annual_leave.days")}
          disabled={busy}
          required
          value={days}
          onChange={(event) => {
            setDays(event.target.value);
            setKey(uuid());
          }}
        />
      </div>
      {action === "adjust" && <p className="text-secondary">{t("annual_leave.change_hint")}</p>}
      <InputField
        size="xl"
        orientation="vertical"
        label={t("annual_leave.reason")}
        required={action === "adjust"}
        maxLength={500}
        disabled={busy}
        value={reason}
        onChange={(event) => {
          setReason(event.target.value);
          setKey(uuid());
        }}
      />
      {error}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="text-secondary">
          {t("annual_leave.hours_per_day")} · {format.hours(basis)}
          {days && ` · ${format.days(Number(days) * basis, basis)} = ${format.hours(Number(days) * basis)}`}
        </span>
        <Button
          type="submit"
          variant="primary"
          size="md"
          stretch="auto"
          label={t(`annual_leave.${action}`)}
          disabled={busy || !valid}
        />
      </div>
    </form>
  );
}

function Assignments({ members, assignments, api, refresh }: FormProps & Pick<Props, "assignments">) {
  const { t } = useTranslation();
  const { busy, error, run } = useLeaveAction();
  const [manager, setManager] = useState<string | null>(null);
  const [employee, setEmployee] = useState<string | null>(null);
  const managerUser = members.find((item) => item.id === manager)?.member;
  const available = members.filter(
    (item) =>
      item.id !== manager &&
      !assignments.some((pair) => pair.manager.id === managerUser?.id && pair.employee.id === item.member.id)
  );
  const valid = managerUser && available.some((item) => item.id === employee);
  return (
    <section className="space-y-4">
      <div>
        <h2 className="text-base font-semibold">{t("annual_leave.assign_manager")}</h2>
        <p className="mt-1 text-secondary">{t("annual_leave.assign_hint")}</p>
      </div>
      <form
        className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,14rem),1fr))] items-end gap-3 [&_button]:w-full"
        onSubmit={(event) => {
          event.preventDefault();
          if (!valid || !manager || !employee) return;
          void run(async () => {
            await api.createManagerAssignment(manager, employee);
            setEmployee(null);
            await refresh();
          });
        }}
      >
        <MemberField
          label={t("annual_leave.manager")}
          members={members}
          value={manager}
          disabled={busy}
          onChange={(value) => {
            setManager(value);
            setEmployee(null);
          }}
        />
        <MemberField
          label={t("annual_leave.employee")}
          members={available}
          value={employee}
          disabled={busy || !manager}
          onChange={setEmployee}
        />
        <Button
          type="submit"
          variant="primary"
          size="md"
          stretch="auto"
          label={t("annual_leave.assign")}
          disabled={busy || !valid}
        />
      </form>
      {error}
      {assignments.length > 0 && (
        <LeaveTable headers={[t("annual_leave.manager"), t("annual_leave.employee"), t("annual_leave.actions")]}>
          {assignments.map((pair) => (
            <TableRow key={pair.id}>
              <TableCell>{userName(pair.manager)}</TableCell>
              <TableCell>{userName(pair.employee)}</TableCell>
              <TableCell>
                <Button
                  variant="secondary"
                  size="sm"
                  stretch="auto"
                  label={t("remove")}
                  disabled={busy}
                  onClick={() => {
                    if (
                      !window.confirm(
                        t("annual_leave.unassign_confirm", {
                          manager: userName(pair.manager),
                          employee: userName(pair.employee),
                        })
                      )
                    )
                      return;
                    void run(async () => {
                      await api.removeManagerAssignment(pair.id);
                      await refresh();
                    });
                  }}
                />
              </TableCell>
            </TableRow>
          ))}
        </LeaveTable>
      )}
    </section>
  );
}
