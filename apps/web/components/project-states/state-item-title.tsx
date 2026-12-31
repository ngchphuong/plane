/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState, type SetStateAction } from "react";
import { observer } from "mobx-react";
import { Badge } from "@makeplane/propel/components/badge";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import { DragDropOutline } from "@makeplane/propel/icons";
// plane imports
import { StateGroupIcon } from "@plane/blocks/icons";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import type { IState, TStateOperationsCallbacks } from "@plane/types";
import { cn } from "@plane/utils";
// local imports
import { useProjectState } from "@/hooks/store/use-project-state";
import { StateQuickActions } from "./options";

export type TStateItemTitleProps = {
  stateCount: number;
  state: IState;
  shouldShowDescription?: boolean;
  setUpdateStateModal: (value: SetStateAction<boolean>) => void;
  disabled: boolean;
  stateOperationsCallbacks: Pick<TStateOperationsCallbacks, "markStateAsDefault" | "deleteState" | "updateState">;
};

export const StateItemTitle = observer(function StateItemTitle(props: TStateItemTitleProps) {
  const { stateCount, setUpdateStateModal, disabled, state, shouldShowDescription = true } = props;
  // plane hooks
  const { t } = useTranslation();
  const [saving, setSaving] = useState(false);
  // store hooks
  const { getStatePercentageInGroup } = useProjectState();
  // derived values
  const statePercentage = getStatePercentageInGroup(state.id);
  const percentage = statePercentage ? statePercentage / 100 : undefined;
  const hasDescription = shouldShowDescription && !!state.description && state.description.trim() !== "";
  const requirementLabel = t("work_item_time.require_on_entry");

  const updateRequirement = async (checked: boolean) => {
    if (disabled || saving) return;
    setSaving(true);
    try {
      await props.stateOperationsCallbacks.updateState(state.id, { require_actual_time_on_entry: checked });
    } catch {
      setToast({ type: "error", title: t("error"), message: t("something_went_wrong_please_try_again") });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className={cn("flex w-full flex-wrap items-center gap-2", { "items-start": hasDescription })}>
      <div className={cn("flex min-w-0 flex-1 items-center gap-2", { "items-start": hasDescription })}>
        {/* drag handle */}
        {!disabled && stateCount != 1 && (
          <div className="absolute top-1/2 -left-1.5 hidden -translate-y-1/2 items-center justify-center rounded-sm border border-subtle bg-layer-2 py-0.5 text-secondary transition-colors group-hover:flex hover:bg-layer-2-hover hover:text-primary">
            <DragDropOutline className="size-3" />
          </div>
        )}
        {/* state icon */}
        <StateGroupIcon
          stateGroup={state.group}
          color={state.color}
          size="lg"
          percentage={percentage}
          className={cn({ "mt-1": hasDescription })}
        />
        {/* state title and description */}
        <div className="min-w-0 wrap-anywhere">
          <h6 className="text-body-sm-medium">{state.name}</h6>
          {hasDescription && <p className="text-caption-sm-regular text-secondary">{state.description}</p>}
        </div>
      </div>
      <div className="order-last w-full sm:order-none sm:w-auto sm:max-w-1/2">
        <Checkbox
          label={requirementLabel}
          aria-label={`${requirementLabel} — ${state.name}`}
          checked={!!state.require_actual_time_on_entry}
          disabled={disabled || saving}
          onCheckedChange={updateRequirement}
        />
      </div>
      <div className={cn("flex shrink-0 items-center gap-2", { "mt-1": hasDescription })}>
        {state.default && <Badge size="xs" variant="neutral" label={t("common.default")} />}
        {!disabled && (
          <StateQuickActions
            totalStates={stateCount}
            state={state}
            onEdit={() => setUpdateStateModal(true)}
            stateOperationsCallbacks={props.stateOperationsCallbacks}
          />
        )}
      </div>
    </div>
  );
});
