/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import assert from "node:assert/strict";
import { test } from "node:test";
import { formatWorkItemTime, parseWorkItemTime } from "./work-item-time.ts";

test("durations normalize to whole minutes, blank clears the time", () => {
  assert.equal(parseWorkItemTime("8"), 480);
  assert.equal(parseWorkItemTime("2h"), 120);
  assert.equal(parseWorkItemTime("2h 05m"), 125);
  assert.equal(parseWorkItemTime(" 0H30M "), 30);
  assert.equal(parseWorkItemTime("125m"), 125);
  assert.equal(parseWorkItemTime("2147483647m"), 2147483647);
  assert.equal(parseWorkItemTime(" "), null);
});

test("invalid durations are rejected", () => {
  for (const input of ["0", "0h 0m", "-2h", "2h 60m", "2m 5h", "1.5", "2 hours", "2147483648m"]) {
    assert.equal(parseWorkItemTime(input), undefined, input);
  }
});

test("working days and weeks are converted to eight-hour days and forty-hour weeks", () => {
  assert.equal(parseWorkItemTime("3w 4d 12h"), 164 * 60);
  assert.equal(parseWorkItemTime("1W1D1H1M"), 49 * 60 + 1);
  assert.equal(parseWorkItemTime("2d 30m"), 990);
  for (const input of ["1w 2", "1d 1w", "2w 2w", "2.5d", "1w -2h", "900000w"]) {
    assert.equal(parseWorkItemTime(input), undefined, input);
  }
});

test("only explicit remaining estimate can be set to zero", () => {
  for (const input of ["0", "0m", "0h 0m"]) {
    assert.equal(parseWorkItemTime(input), undefined);
    assert.equal(parseWorkItemTime(input, true), 0);
  }
  assert.equal(parseWorkItemTime("", true), null);
  assert.equal(parseWorkItemTime("-1m", true), undefined);
  assert.equal(formatWorkItemTime(0), "0m");
  for (const minutes of [1, 60, 125, 480, 2400, 2147483647]) {
    assert.equal(parseWorkItemTime(formatWorkItemTime(minutes)), minutes);
  }
});
