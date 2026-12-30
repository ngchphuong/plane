/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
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
import {
  Drawer,
  DrawerBody,
  DrawerClose,
  DrawerHeader,
  DrawerPanel,
  DrawerTitle,
} from "@makeplane/propel/components/drawer";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { SelectField } from "@makeplane/propel/components/select-field";
import { TextAreaField } from "@makeplane/propel/components/text-area-field";
import { CloseOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import type { IAnnualLeavePeriod, IAnnualLeaveRequestDetail, TAnnualLeaveRequestStatus } from "@plane/types";
import type { AnnualLeaveService } from "@/services/annual-leave.service";
import { RequestForm } from "./request-form";
import { BalanceImpact, LoadingState, RequestStatus, useLeaveAction, useLeaveFormat, userName } from "./shared";

type Props = {
  api: AnnualLeaveService;
  requestId: string;
  periods: IAnnualLeavePeriod[];
  scope: string;
  userId: string;
  admin: boolean;
  canManage: boolean;
  close: () => void;
  refresh: () => Promise<void>;
};

type Action = "approve" | "reject" | "cancel" | "change";
const actionLabels = {
  approve: "annual_leave.approve",
  reject: "annual_leave.reject",
  cancel: "annual_leave.cancel_request",
  change: "annual_leave.change_status",
} as const;

export function RequestDetail({ api, requestId, periods, scope, userId, admin, canManage, close, refresh }: Props) {
  const { t } = useTranslation();
  const format = useLeaveFormat();
  const [editing, setEditing] = useState(false);
  const [action, setAction] = useState<Action | null>(null);
  const {
    data: request,
    error,
    mutate,
    isValidating,
  } = useSWR([scope, "detail", requestId], () => api.getRequest(requestId), {
    revalidateOnMount: true,
    dedupingInterval: 0,
    revalidateOnFocus: false,
    revalidateOnReconnect: false,
  });
  const owner = request?.employee.id === userId;
  const pending = request?.status === "pending";
  const finish = async () => {
    close();
    await refresh();
  };
  return (
    <Drawer
      open
      modal
      swipeDirection="right"
      onOpenChange={(open) => {
        if (!open && !action) close();
      }}
    >
      <DrawerPanel variant="overlay" side="end" size="md" backdrop>
        <DrawerHeader>
          <DrawerTitle>{t("annual_leave.request_details")}</DrawerTitle>
          <DrawerClose
            render={
              <IconButton size="md" variant="ghost" aria-label={t("close")} icon={<Icon icon={CloseOutline} />} />
            }
          />
        </DrawerHeader>
        <DrawerBody>
          {error || !request || isValidating ? (
            <LoadingState error={error} retry={mutate} />
          ) : editing ? (
            <RequestForm
              api={api}
              periods={periods}
              request={request}
              stopEditing={() => setEditing(false)}
              refresh={finish}
            />
          ) : (
            <div className="space-y-6 pe-1 text-body-sm-regular text-secondary">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-base font-semibold text-primary">{userName(request.employee)}</h2>
                  <p>
                    {t("annual_leave.submitted_on")} · {format.timestamp(request.created_at)}
                  </p>
                </div>
                <RequestStatus status={request.status} />
              </div>
              <div>
                <h3 className="mb-1 text-body-sm-medium text-primary">{t("annual_leave.reason")}</h3>
                <p className="break-words whitespace-pre-wrap">{request.reason || "—"}</p>
              </div>
              <div className="rounded-lg bg-layer-1 p-3 tabular-nums">
                <div className="max-h-60 space-y-2 overflow-y-auto">
                  {request.days.map((day) => (
                    <div className="flex flex-wrap justify-between gap-2" key={day.id}>
                      <span>
                        {format.date(day.local_date)} · {t(`annual_leave.${day.unit}`)}
                      </span>
                      <span>{format.duration(day.minutes)}</span>
                    </div>
                  ))}
                </div>
                <div className="mt-3 flex flex-wrap justify-between gap-2 border-t border-subtle pt-2 font-semibold text-primary">
                  <span>{t("annual_leave.preview_total")}</span>
                  {format.total(request.breakdown_by_year, request.total_minutes)}
                </div>
              </div>
              <BalanceImpact rows={request.breakdown_by_year} impact={pending ? "approval" : "current"} />
              {request.status === "cancelled" ? (
                <p>{t("annual_leave.terminal_hint")}</p>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {owner && pending && (
                    <>
                      <Button
                        size="md"
                        stretch="auto"
                        variant="primary"
                        label={t("annual_leave.edit_request")}
                        onClick={() => setEditing(true)}
                      />
                      <Button
                        size="md"
                        stretch="auto"
                        variant="secondary"
                        label={t(actionLabels.cancel)}
                        onClick={() => setAction("cancel")}
                      />
                    </>
                  )}
                  {!owner && canManage && pending && (
                    <>
                      <Button
                        size="md"
                        stretch="auto"
                        variant="primary"
                        label={t(actionLabels.approve)}
                        onClick={() => setAction("approve")}
                      />
                      <Button
                        size="md"
                        stretch="auto"
                        variant="secondary"
                        label={t(actionLabels.reject)}
                        onClick={() => setAction("reject")}
                      />
                    </>
                  )}
                  {!owner && admin && (
                    <Button
                      size="md"
                      stretch="auto"
                      variant="secondary"
                      label={t(actionLabels.change)}
                      onClick={() => setAction("change")}
                    />
                  )}
                </div>
              )}
              <section>
                <h3 className="mb-3 text-body-sm-medium text-primary">{t("annual_leave.timeline")}</h3>
                <ol className="space-y-4 border-s border-subtle ps-4">
                  {request.timeline.map((event) => (
                    <li key={event.id}>
                      <p className="font-medium text-primary">
                        {!event.from_status
                          ? t("annual_leave.submitted_on")
                          : event.from_status === event.to_status
                            ? t("annual_leave.request_updated")
                            : t("annual_leave.status_changed", {
                                previous: t(`annual_leave.${event.from_status}`),
                                current: t(`annual_leave.${event.to_status}`),
                              })}
                      </p>
                      <p className="text-body-xs-regular text-tertiary">
                        {userName(event.actor)} · {format.timestamp(event.created_at)}
                      </p>
                      {event.reason && <p className="mt-1 break-words whitespace-pre-wrap">{event.reason}</p>}
                    </li>
                  ))}
                </ol>
              </section>
              {action && (
                <Decision
                  api={api}
                  request={request}
                  action={action}
                  admin={admin}
                  dismiss={() => setAction(null)}
                  finish={finish}
                />
              )}
            </div>
          )}
        </DrawerBody>
      </DrawerPanel>
    </Drawer>
  );
}

function Decision({
  api,
  request,
  action,
  admin,
  dismiss,
  finish,
}: {
  api: AnnualLeaveService;
  request: IAnnualLeaveRequestDetail;
  action: Action;
  admin: boolean;
  dismiss: () => void;
  finish: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const { busy, error, run, clearError } = useLeaveAction();
  const [reason, setReason] = useState("");
  const [target, setTarget] = useState<TAnnualLeaveRequestStatus | null>(
    action === "change" ? null : ({ approve: "approved", reject: "rejected", cancel: "cancelled" } as const)[action]
  );
  const needsReason = action === "change" || (action === "reject" && !admin);
  const insufficient = target === "approved" && request.breakdown_by_year.some((item) => item.after_minutes < 0);
  const valid = target && !insufficient && (!needsReason || !!reason.trim());
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) dismiss();
      }}
    >
      <DialogContent size="sm">
        <form
          className="flex min-h-0 flex-1 flex-col"
          onSubmit={(event) => {
            event.preventDefault();
            if (!target || !valid) return;
            void run(async () => {
              if (action === "change") await api.changeStatus(request.id, target, reason.trim(), request.updated_at);
              else await api.requestAction(request.id, action, reason.trim(), request.updated_at);
              await finish();
            });
          }}
        >
          <DialogMain>
            <DialogHeader>
              <DialogHeading>
                <DialogTitle>
                  {t(actionLabels[action])} · {userName(request.employee)}
                </DialogTitle>
              </DialogHeading>
            </DialogHeader>
            <DialogBody>
              <div className="space-y-4">
                {action === "change" && (
                  <SelectField<TAnnualLeaveRequestStatus>
                    size="xl"
                    width="fit"
                    label={t("annual_leave.new_status")}
                    placeholder={t("annual_leave.new_status")}
                    value={target}
                    disabled={busy}
                    onValueChange={(value) => {
                      setTarget(value);
                      clearError();
                    }}
                    options={(["pending", "approved", "rejected", "cancelled"] as const)
                      .filter((value) => value !== request.status)
                      .map((value) => ({ value, label: t(`annual_leave.${value}`) }))}
                  />
                )}
                {target && (
                  <>
                    <p>
                      {target === "cancelled"
                        ? t("annual_leave.cancel_confirm")
                        : t("annual_leave.confirm_action", {
                            previous: t(`annual_leave.${request.status}`),
                            current: t(`annual_leave.${target}`),
                          })}
                    </p>
                    <BalanceImpact
                      rows={request.breakdown_by_year}
                      impact={target === "approved" || request.status === "approved" ? "change" : "unchanged"}
                    />
                  </>
                )}
                {needsReason && (
                  <TextAreaField
                    size="xl"
                    label={t("annual_leave.reason")}
                    required
                    rows={3}
                    maxLength={500}
                    value={reason}
                    disabled={busy}
                    onChange={(event) => {
                      setReason(event.target.value);
                      clearError();
                    }}
                  />
                )}
                {error}
              </div>
            </DialogBody>
          </DialogMain>
          <DialogActions>
            <Button
              size="sm"
              stretch="auto"
              variant="secondary"
              label={t(action === "cancel" ? "annual_leave.keep_request" : "cancel")}
              disabled={busy}
              onClick={dismiss}
            />
            <Button
              type="submit"
              size="sm"
              stretch="auto"
              variant="primary"
              label={t("confirm")}
              disabled={!valid || busy}
              loading={busy}
            />
          </DialogActions>
        </form>
      </DialogContent>
    </Dialog>
  );
}
