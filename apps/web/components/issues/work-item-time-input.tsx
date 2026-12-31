/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { InputField } from "@makeplane/propel/components/input-field";
import { useTranslation } from "@plane/i18n";
import { formatWorkItemTime, parseWorkItemTime } from "@/helpers/work-item-time";

type Props = {
  label: string;
  value: number | null | undefined;
  onChange: (minutes: number | null | undefined) => void;
  required?: boolean;
  allowZero?: boolean;
  hideLabel?: boolean;
  hint?: string;
  disabled?: boolean;
  tabIndex?: number;
  orientation?: "horizontal" | "vertical";
  commitOnBlur?: boolean;
};

export function WorkItemTimeInput({
  label,
  value,
  onChange,
  required,
  commitOnBlur,
  allowZero,
  hideLabel,
  ...props
}: Props) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<string | null>(null);
  const minutes = draft === null ? value : parseWorkItemTime(draft, allowZero);
  const error = allowZero ? t("work_item_time.invalid_zero") : t("work_item_time.invalid");
  const invalid = draft !== null && (minutes === undefined || (required && minutes === null));

  return (
    <InputField
      size={commitOnBlur ? "md" : "lg"}
      orientation="vertical"
      {...props}
      label={commitOnBlur || hideLabel ? undefined : label}
      aria-label={label}
      required={required}
      placeholder={props.disabled ? t("common.none") : formatWorkItemTime(150)}
      value={draft ?? (value == null ? "" : formatWorkItemTime(value))}
      error={invalid ? error : undefined}
      onChange={(event) => {
        const input = event.currentTarget;
        const next = parseWorkItemTime(input.value, allowZero);
        input.setCustomValidity(next === undefined || (required && next === null) ? error : "");
        setDraft(input.value);
        if (!commitOnBlur) onChange(next);
      }}
      onBlur={() => {
        if (draft === null || invalid) return;
        setDraft(null);
        if (commitOnBlur && minutes !== (value ?? null)) onChange(minutes);
      }}
      onKeyDown={(event) => {
        if (hideLabel && event.key.startsWith("Arrow")) event.stopPropagation();
        if (!commitOnBlur) return;
        if (event.key === "Escape") {
          event.stopPropagation();
          event.currentTarget.setCustomValidity("");
          setDraft(null);
        }
        if (event.key === "Enter") event.currentTarget.blur();
      }}
    />
  );
}
