/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { convertMinutesToHoursMinutesString } from "@plane/utils";

// Bare numbers are hours. A workweek is five eight-hour days.
export function parseWorkItemTime(input: string, allowZero = false): number | null | undefined {
  const text = input.trim();
  if (!text) return null;
  const match = /^(?:(\d+)\s*w\s*)?(?:(\d+)\s*d\s*)?(?:(\d+)\s*h\s*)?(?:(\d+)\s*m)?$/i.exec(
    /^\d+$/.test(text) ? text + "h" : text
  );
  if (!match || (match[3] && Number(match[4]) >= 60)) return undefined;
  const [, weeks = 0, days = 0, hours = 0, minutes = 0] = match;
  const total = ((Number(weeks) * 5 + Number(days)) * 8 + Number(hours)) * 60 + Number(minutes);
  return total >= (allowZero ? 0 : 1) && total <= 2147483647 ? total : undefined;
}

export const formatWorkItemTime = (minutes: number) => convertMinutesToHoursMinutesString(minutes).trim() || "0m";
