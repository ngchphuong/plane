/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import assert from "node:assert/strict";
import { test } from "node:test";

import { SUPPORTED_LANGUAGES } from "../constants/language";
import { i18nInstance, setLanguage } from "./index";

for (const { value } of SUPPORTED_LANGUAGES) {
  test(`work log prompts preserve the destination state and duration syntax in ${value}`, async () => {
    await setLanguage(value);
    const { work_item_time }: typeof import("../locales/en/common.json") = (
      await import(`../locales/${value}/common.json`)
    ).default;
    assert.equal(i18nInstance.t("work_item_time.require_on_entry"), work_item_time.require_on_entry);
    assert.match(work_item_time.move_to, /\{state\}/);
    assert.notEqual(work_item_time.spent, work_item_time.total);
    assert.match(work_item_time.duration_hint, /3w 4d 12h 30m/);
    assert.match(i18nInstance.t("work_item_time.invalid"), /2h 30m/);
  });
}
