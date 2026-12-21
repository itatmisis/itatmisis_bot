import assert from "node:assert/strict";
import test from "node:test";
import { matchesAdminPeriod } from "../src/eventSchedule.ts";

test("working list keeps live dates and editable undated drafts; history stays accessible", () => {
  const now = Date.parse("2026-03-01T10:00:00Z");
  const item = (status, occurrence) => ({ status, next_occurrence: occurrence });
  const hourLater = { status: "scheduled", ends_at: "2026-03-01T11:00:00Z" };
  const ended = { status: "completed", ends_at: "2026-03-01T10:00:00Z" };
  assert.equal(matchesAdminPeriod(item("published", hourLater), "active", now), true);
  assert.equal(matchesAdminPeriod(item("draft", null), "active", now), true);
  assert.equal(matchesAdminPeriod(item("published", ended), "active", now), false);
  assert.equal(matchesAdminPeriod(item("cancelled", hourLater), "active", now), false);
  assert.equal(matchesAdminPeriod(item("published", { ...hourLater, status: "cancelled" }), "active", now), false);
  assert.equal(matchesAdminPeriod(item("published", ended), "past", now), true);
  assert.equal(matchesAdminPeriod(item("archived", ended), "all", now), true);
});
