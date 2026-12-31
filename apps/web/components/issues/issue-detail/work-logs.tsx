/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
import { Avatar } from "@makeplane/propel/components/avatar";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { DeleteOutline, EditOutline, TimeTrackingOutline } from "@makeplane/propel/icons";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import type { TWorkLog } from "@plane/types";
import { getFileURL, renderFormattedDate } from "@plane/utils";
import { LiteTextEditor } from "@/components/editor/lite-text";
import { formatWorkItemTime } from "@/helpers/work-item-time";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useMember } from "@/hooks/store/use-member";
import { useWorkspace } from "@/hooks/store/use-workspace";
import { useUser } from "@/hooks/store/user";
import { useWorkLogPermissions } from "@/hooks/use-can-edit-work-item-time";

type Props = { workspaceSlug: string; projectId: string; issueId: string };

export const LogWorkButton = observer(function LogWorkButton({ workspaceSlug, projectId, issueId }: Props) {
  const { t } = useTranslation();
  const { issue, openWorkLog } = useIssueDetail();
  const { canLog } = useWorkLogPermissions(projectId);
  const item = issue.getIssueById(issueId);
  if (!canLog || !item || item.archived_at) return null;
  return (
    <Button
      variant="secondary"
      size="sm"
      stretch="auto"
      icon={<Icon icon={TimeTrackingOutline} />}
      label={t("work_item_time.log_work")}
      onClick={() => openWorkLog(workspaceSlug, projectId, item)}
    />
  );
});

const WorkLogAuthor = observer(function WorkLogAuthor({ userId }: { userId: string | null }) {
  const { t } = useTranslation();
  const { getUserDetails } = useMember();
  const author = userId ? getUserDetails(userId) : undefined;
  const name = author?.display_name || t("work_item_time.unknown_user");
  return (
    <span className="flex min-w-0 items-center gap-2">
      <Avatar size="2xs" alt="" fallback={name[0]?.toUpperCase()} src={getFileURL(author?.avatar_url ?? "")} />
      <span className="truncate text-body-xs-medium text-primary" title={name}>
        {name}
      </span>
    </span>
  );
});

type WorkLogsProps = Props & { view: "contributors" | "history"; disabled?: boolean };

export const WorkLogs = observer(function WorkLogs(props: WorkLogsProps) {
  const { workspaceSlug, projectId, issueId, view } = props;
  const { t } = useTranslation();
  const { fetchWorkLogs, workLogs } = useIssueDetail();
  const summary = workLogs.get(issueId);
  const { error, mutate, isValidating } = useSWR(
    ["issue-work-logs", workspaceSlug, projectId, issueId],
    () => fetchWorkLogs(workspaceSlug, projectId, issueId),
    { revalidateOnMount: view === "contributors" || !summary, revalidateOnFocus: true, shouldRetryOnError: false }
  );

  if (error && !summary)
    return (
      <div role="alert" className="flex flex-wrap items-center gap-2 text-body-xs-regular text-danger-primary">
        {t("work_item_time.load_error")}
        <Button
          size="sm"
          variant="ghost"
          stretch="auto"
          label={t("common.retry")}
          loading={isValidating}
          onClick={() => void mutate()}
        />
      </div>
    );
  if (!summary || !summary.results.length)
    return (
      <p role="status" className="text-body-xs-regular text-tertiary">
        {summary ? t("work_item_time.no_logs") : t("common.loading")}
      </p>
    );

  if (view === "history") return <WorkLogHistory {...props} logs={summary.results} />;

  return (
    <ul className="space-y-2.5 text-body-xs-regular tabular-nums">
      {summary.contributors.map(({ user_id, minutes, percentage }) => (
        <li key={user_id ?? "unknown"} className="grid grid-cols-[1fr_auto_4rem] items-center gap-2">
          <WorkLogAuthor userId={user_id} />
          <span className="text-secondary">{formatWorkItemTime(minutes)}</span>
          <span className="text-right text-primary">{percentage}%</span>
        </li>
      ))}
    </ul>
  );
});

function startedAt(log: TWorkLog) {
  return renderFormattedDate(new Date(log.started_at), "MMM d, yyyy h:mm a");
}

const WorkLogHistory = observer(function WorkLogHistory(props: Props & { logs: TWorkLog[]; disabled?: boolean }) {
  const { workspaceSlug, projectId, issueId, logs, disabled } = props;
  const { t } = useTranslation();
  const { issue, openWorkLog, deleteWorkLog } = useIssueDetail();
  const { data: user } = useUser();
  const { canLog, isAdmin } = useWorkLogPermissions(projectId);
  const workspaceId = useWorkspace().getWorkspaceBySlug(workspaceSlug)?.id;
  const [selected, setSelected] = useState<TWorkLog | null>(null);
  const [deleting, setDeleting] = useState(false);
  const item = issue.getIssueById(issueId);
  if (!item) return null;

  const remove = async () => {
    if (!selected || deleting) return;
    setDeleting(true);
    try {
      await deleteWorkLog(workspaceSlug, projectId, issueId, selected.id);
      setSelected(null);
    } catch {
      setToast({ type: "error", title: t("work_item_time.delete_error") });
    } finally {
      setDeleting(false);
    }
  };

  return (
    <>
      <ol className="divide-y divide-subtle">
        {logs.map((log) => (
          <li key={log.id} className="space-y-2 py-4 first:pt-0">
            <div className="flex flex-wrap items-center gap-2">
              <WorkLogAuthor userId={log.user_id} />
              <span className="text-body-sm-medium text-primary tabular-nums">{formatWorkItemTime(log.minutes)}</span>
              <time
                dateTime={log.started_at}
                title={t("work_item_time.started_at")}
                className="text-caption-md-regular text-tertiary"
              >
                {startedAt(log)}
              </time>
              {!disabled && !item.archived_at && canLog && (isAdmin || user?.id === log.user_id) && (
                <div className="ml-auto flex items-center gap-1">
                  <IconButton
                    size="sm"
                    variant="ghost"
                    aria-label={t("common.edit")}
                    icon={<Icon icon={EditOutline} />}
                    onClick={() => openWorkLog(workspaceSlug, projectId, item, log)}
                  />
                  <IconButton
                    size="sm"
                    variant="ghost"
                    aria-label={t("common.delete")}
                    icon={<Icon icon={DeleteOutline} />}
                    onClick={() => setSelected(log)}
                  />
                </div>
              )}
            </div>
            {workspaceId && log.description_html && (
              <LiteTextEditor
                key={log.updated_at}
                editable={false}
                id={log.id}
                initialValue={log.description_html}
                workspaceId={workspaceId}
                workspaceSlug={workspaceSlug}
                projectId={projectId}
                showPlaceholderOnEmpty={false}
                containerClassName="p-0!"
                displayConfig={{ fontSize: "small-font" }}
                parentClassName="border-none pl-7"
              />
            )}
          </li>
        ))}
      </ol>
      {selected && (
        <ConfirmDialog
          isOpen
          title={t("work_item_time.delete_confirm")}
          content={
            <span className="flex flex-wrap items-center gap-2">
              <WorkLogAuthor userId={selected.user_id} />
              <span>{formatWorkItemTime(selected.minutes)}</span>
              <time dateTime={selected.started_at}>{startedAt(selected)}</time>
            </span>
          }
          isSubmitting={deleting}
          handleClose={() => setSelected(null)}
          handleSubmit={remove}
        />
      )}
    </>
  );
});
