export type BootStage =
  | "document"
  | "telegram_sdk"
  | "module"
  | "react"
  | "auth"
  | "bootstrap"
  | "recovery";

export type BootOutcome = "started" | "ok" | "timeout" | "error" | "missing";

export type BootEvent =
  | "boot_started"
  | "telegram_sdk_ready"
  | "app_module_started"
  | "auth_started"
  | "auth_succeeded"
  | "boot_succeeded"
  | "boot_failed"
  | "recovery_shown";

interface BootController {
  mark(event: BootEvent, stage: BootStage, outcome: BootOutcome): void;
  stage(stage: BootStage): void;
  setVersion(version: string): void;
  complete(succeeded?: boolean): void;
  recover(stage: BootStage, outcome: BootOutcome): void;
  retry(): void;
}

declare global {
  interface Window {
    __ITAM_BOOT__?: BootController;
    __ITAM_CLIENT_REQUEST_ID__?: string;
    __ITAM_TELEGRAM_READY__?: Promise<unknown>;
  }
}

export function markBoot(event: BootEvent, stage: BootStage, outcome: BootOutcome): void {
  window.__ITAM_BOOT__?.mark(event, stage, outcome);
}

export function stageBoot(stage: BootStage): void {
  window.__ITAM_BOOT__?.stage(stage);
}

export function setBootVersion(version: string): void {
  window.__ITAM_BOOT__?.setVersion(version);
}

let bootCompleted = false;

export function isBootCompleted(): boolean {
  return bootCompleted;
}

export function completeBoot(succeeded = false): void {
  bootCompleted = true;
  window.__ITAM_BOOT__?.complete(succeeded);
}

export function recoverBoot(stage: BootStage, outcome: BootOutcome): void {
  window.__ITAM_BOOT__?.recover(stage, outcome);
}

export function retryBoot(): void {
  if (window.__ITAM_BOOT__) {
    window.__ITAM_BOOT__.retry();
    return;
  }
  window.location.reload();
}
