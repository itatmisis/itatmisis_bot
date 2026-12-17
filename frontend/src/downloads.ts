import { telegram } from "./telegram";

export interface PreparedDownload {
  url: string;
  filename: string;
  expires_in: number;
}

export async function savePreparedDownload(
  file: PreparedDownload,
): Promise<"downloaded" | "opened" | "cancelled"> {
  const webApp = telegram();
  const inTelegram = Boolean(webApp?.initData);
  if (
    inTelegram && webApp?.downloadFile &&
    webApp.isVersionAtLeast?.("8.0") && file.url.startsWith("https://")
  ) {
    try {
      return await new Promise<"downloaded" | "cancelled">((resolve) => {
        webApp.downloadFile!(
          { url: file.url, file_name: file.filename },
          (accepted) => resolve(accepted ? "downloaded" : "cancelled"),
        );
      });
    } catch {
      // Older clients may expose the method without implementing it.
    }
  }
  if (inTelegram && webApp) {
    webApp.openLink(file.url);
    return "opened";
  }
  // A real attachment URL also works in mobile browsers without Blob URLs
  // or a Web Share call that loses user activation while the file is generated.
  const anchor = document.createElement("a");
  anchor.href = file.url;
  anchor.download = file.filename;
  // Do not open a popup after an async request: mobile browsers can block it
  // once user activation expires. Content-Disposition keeps this page open.
  anchor.target = "_self";
  anchor.rel = "noopener noreferrer";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  return "downloaded";
}

export async function saveBlob(
  blob: Blob,
  filename: string,
): Promise<"downloaded" | "shared"> {
  const webApp = telegram();
  const mobilePlatform =
    webApp?.platform === "android" ||
    webApp?.platform === "ios" ||
    /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent);
  const file = new File([blob], filename, {
    type: blob.type || "application/octet-stream",
  });
  if (
    mobilePlatform &&
    typeof navigator.share === "function" &&
    (!navigator.canShare || navigator.canShare({ files: [file] }))
  ) {
    try {
      await navigator.share({ files: [file], title: filename });
      return "shared";
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError")
        throw new Error("Сохранение файла отменено");
      // Some embedded browsers expose Web Share but reject files. In that
      // case continue with the regular download instead of reporting success.
    }
  }
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  window.setTimeout(() => {
    anchor.remove();
    URL.revokeObjectURL(url);
  }, 60_000);
  return "downloaded";
}
