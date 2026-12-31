/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useRef, useState } from "react";
import { format } from "date-fns";
import { observer } from "mobx-react";
import { Button } from "@makeplane/propel/components/button";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { InputField } from "@makeplane/propel/components/input-field";
import { Field } from "@makeplane/propel/components/field";
import { RadioGroup } from "@makeplane/propel/components/radio";
import { RadioGroupFieldOption } from "@makeplane/propel/components/radio-group-field";
import type { EditorRefApi } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import { EFileAssetType } from "@plane/types";
import type { TWorkLogInput } from "@plane/types";
import { isCommentEmpty } from "@plane/utils";
import { LiteTextEditor } from "@/components/editor/lite-text";
import { formatWorkItemTime } from "@/helpers/work-item-time";
import { useEditorAsset } from "@/hooks/store/use-editor-asset";
import { useProject } from "@/hooks/store/use-project";
import { useWorkspace } from "@/hooks/store/use-workspace";
import type { IIssueDetail } from "@/store/issue/issue-details/root.store";
import { WorkItemTimeInput } from "./work-item-time-input";

type Props = { entry: NonNullable<IIssueDetail["timeEntry"]> };
type RemainingAction = TWorkLogInput["remaining_action"];

export const LogWorkModal = observer(function LogWorkModal({ entry }: Props) {
  const { issue, projectId, workspaceSlug, stateName, log, close } = entry;
  const { t } = useTranslation();
  const { getProjectById } = useProject();
  const { getWorkspaceBySlug } = useWorkspace();
  const { uploadEditorAsset, duplicateEditorAsset } = useEditorAsset();
  const identifier = getProjectById(projectId)?.identifier;
  const editor = useRef<EditorRefApi>(null);
  const [minutes, setMinutes] = useState<number | null | undefined>(log?.minutes);
  const [initialDate] = useState(() => format(log ? new Date(log.started_at) : new Date(), "yyyy-MM-dd'T'HH:mm"));
  const [startedAt, setStartedAt] = useState(initialDate);
  const [action, setAction] = useState<RemainingAction>("auto");
  const [amount, setAmount] = useState<number | null>();
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const remaining = issue.remaining_minutes;
  const needsAmount = action === "set" || action === "reduce";
  const start = new Date(startedAt);
  const valid =
    !!minutes && !Number.isNaN(start.getTime()) && start.getFullYear() <= 9999 && (!needsAmount || amount != null);

  const save = async () => {
    if (!valid || !minutes || saving) return;
    if (!editor.current?.isEditorReadyToDiscard()) {
      setFailed(true);
      return;
    }
    const { html } = editor.current.getDocument();
    setSaving(true);
    setFailed(false);
    try {
      await entry.save({
        minutes,
        started_at: log && startedAt === initialDate ? log.started_at : start.toISOString(),
        description_html: isCommentEmpty(html) ? "" : html,
        remaining_action: action,
        ...(needsAmount && amount != null ? { remaining_minutes: amount } : {}),
      });
      close();
    } catch {
      setFailed(true);
      setSaving(false);
    }
  };

  return (
    <Dialog
      open
      disablePointerDismissal
      onOpenChange={(open) => {
        if (!open && !saving) close();
      }}
    >
      <DialogContent size="sm">
        <DialogMain>
          <DialogHeader>
            <DialogHeading>
              <DialogTitle>
                {log ? t("work_item_time.edit_log") : t("work_item_time.log_work")}
                {identifier && `: ${identifier}-${issue.sequence_id}`}
              </DialogTitle>
              <DialogDescription>
                {issue.name}
                {stateName && ` · ${t("work_item_time.move_to", { state: stateName })}`}
              </DialogDescription>
            </DialogHeading>
          </DialogHeader>
          <DialogBody tabIndex={0}>
            <form
              id="log-work"
              className="space-y-4"
              onSubmit={(event) => {
                event.preventDefault();
                void save();
              }}
            >
              <div className="flex items-center justify-between rounded-md bg-layer-2 px-3 py-2 text-body-xs-regular">
                <span className="text-secondary">{t("work_item_time.total")}</span>
                <span className="font-medium tabular-nums">{formatWorkItemTime(issue.actual_minutes ?? 0)}</span>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <WorkItemTimeInput
                  label={t("work_item_time.spent")}
                  hint={t("work_item_time.duration_hint")}
                  value={minutes}
                  onChange={setMinutes}
                  disabled={saving}
                  required
                />
                <InputField
                  type="datetime-local"
                  orientation="vertical"
                  size="lg"
                  label={t("work_item_time.started_at")}
                  value={startedAt}
                  onChange={(event) => setStartedAt(event.currentTarget.value)}
                  disabled={saving}
                  required
                />
              </div>
              <fieldset className="min-w-0">
                <legend className="mb-2 text-body-xs-medium">{t("work_item_time.remaining")}</legend>
                <Field>
                  <RadioGroup<RemainingAction>
                    density="comfortable"
                    aria-label={t("work_item_time.remaining")}
                    value={action}
                    disabled={saving}
                    onValueChange={(value) => {
                      setAction(value);
                      setAmount(undefined);
                    }}
                  >
                    <RadioGroupFieldOption
                      size="md"
                      value="auto"
                      label={t("work_item_time.auto")}
                      description={t("work_item_time.auto_hint")}
                    />
                    <RadioGroupFieldOption
                      size="md"
                      value="keep"
                      label={`${t("work_item_time.keep")} (${remaining == null ? t("common.none") : formatWorkItemTime(remaining)})`}
                    />
                    {(["set", "reduce"] as const).map((option) => (
                      <div key={option} className="flex flex-wrap items-center gap-2">
                        <RadioGroupFieldOption
                          size="md"
                          value={option}
                          label={t(`work_item_time.${option}`)}
                          disabled={option === "reduce" && !remaining}
                        />
                        {action === option && (
                          <div className="w-40 max-w-full">
                            <WorkItemTimeInput
                              label={t(`work_item_time.${option}`)}
                              hideLabel
                              allowZero={option === "set"}
                              value={amount}
                              onChange={setAmount}
                              disabled={saving}
                              required
                            />
                          </div>
                        )}
                      </div>
                    ))}
                  </RadioGroup>
                </Field>
              </fieldset>
            </form>
            <fieldset className="mt-4 min-w-0" inert={saving}>
              <legend className="mb-1.5 text-body-xs-medium">{t("work_item_time.description")}</legend>
              <LiteTextEditor
                editable
                ref={editor}
                id="work-description"
                initialValue={log?.description_html ?? ""}
                workspaceId={getWorkspaceBySlug(workspaceSlug)?.id ?? ""}
                workspaceSlug={workspaceSlug}
                projectId={projectId}
                issue_id={issue.id}
                placeholder={t("work_item_time.description")}
                showSubmitButton={false}
                disabledExtensions={["enter-key"]}
                containerClassName="max-h-44 overflow-y-auto overscroll-contain"
                editorClassName="min-h-20"
                uploadFile={async (blockId, file) => {
                  const { asset_id } = await uploadEditorAsset({
                    blockId,
                    data: { entity_identifier: issue.id, entity_type: EFileAssetType.ISSUE_DESCRIPTION },
                    file,
                    projectId,
                    workspaceSlug,
                  });
                  return asset_id;
                }}
                duplicateFile={async (assetId) => {
                  const { asset_id } = await duplicateEditorAsset({
                    assetId,
                    entityId: issue.id,
                    entityType: EFileAssetType.ISSUE_DESCRIPTION,
                    projectId,
                    workspaceSlug,
                  });
                  return asset_id;
                }}
              />
            </fieldset>
            {failed && (
              <p role="alert" className="mt-2 text-body-sm-regular text-danger-primary">
                {t("work_item_time.update_error")}
              </p>
            )}
          </DialogBody>
        </DialogMain>
        <DialogActions>
          <Button
            type="button"
            size="md"
            variant="secondary"
            label={t("common.cancel")}
            stretch="auto"
            onClick={close}
            disabled={saving}
          />
          <Button
            type="submit"
            form="log-work"
            size="md"
            variant="primary"
            label={stateName ? t("work_item_time.save_and_move") : log ? t("common.save") : t("work_item_time.log")}
            stretch="auto"
            disabled={!valid || saving}
            loading={saving}
          />
        </DialogActions>
      </DialogContent>
    </Dialog>
  );
});
