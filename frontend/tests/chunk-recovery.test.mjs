import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";
import test from "node:test";
import vm from "node:vm";

const bootTsSource = stripTypeScriptTypes(
  await readFile(new URL("../src/boot.ts", import.meta.url), "utf8"),
).replace(/^export /gm, "");

test("boot.ts tracks boot completion so post-boot preload errors are not swallowed", () => {
  const calls = [];
  const context = vm.createContext({
    window: {
      __ITAM_BOOT__: {
        complete: (succeeded) => calls.push(["complete", succeeded]),
        recover: (stage, outcome) => calls.push(["recover", stage, outcome]),
      },
      location: { reload: () => calls.push(["reload"]) },
    },
  });
  vm.runInContext(bootTsSource, context);

  assert.equal(context.isBootCompleted(), false);
  context.completeBoot(true);
  assert.equal(context.isBootCompleted(), true);
  assert.deepEqual(calls, [["complete", true]]);
});

test("ChunkErrorBoundary helpers recognize chunk load failures and sanitize telemetry codes", async () => {
  const raw = await readFile(new URL("../src/ChunkErrorBoundary.tsx", import.meta.url), "utf8");
  const start = raw.indexOf("export function isChunkLoadError");
  const end = raw.indexOf("interface ChunkErrorBoundaryProps");
  assert.ok(start >= 0 && end > start);
  const helpers = stripTypeScriptTypes(raw.slice(start, end)).replace(/^export /gm, "");
  const context = vm.createContext({ Error });
  vm.runInContext(helpers, context);

  assert.equal(
    context.isChunkLoadError(new TypeError("Failed to fetch dynamically imported module: /app/assets/AdminView.js")),
    true,
  );
  assert.equal(
    context.isChunkLoadError(new Error("Unable to preload CSS for /app/assets/Student.css")),
    true,
  );
  assert.equal(context.isChunkLoadError(new Error("Importing a module script failed.")), true);
  assert.equal(context.isChunkLoadError(new Error("Load failed")), true);
  assert.equal(context.isChunkLoadError(new Error("Cannot read properties of null")), false);

  assert.equal(context.safeTelemetryCode("eventArchive"), "eventarchive");
  assert.equal(context.safeTelemetryCode("  Student Credit! "), "student_credit_");
  assert.equal(context.safeTelemetryCode("!!!"), "unknown");
});
