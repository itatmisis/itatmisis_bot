// PLAYWRIGHT_MODULE can point to an existing Playwright installation.
import { readFile } from "node:fs/promises";
import assert from "node:assert/strict";
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH });
const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
try {
  await page.setContent(`<main class="app-shell">
    <header class="topbar"><button class="brand-lockup">ITAM</button><span class="topbar__context">Community</span><button class="scan">QR</button></header>
    <section class="page"><nav class="view-switch-sticky">Showcase · Mentors · People</nav><h1>Festival</h1><div style="height:1600px">Events</div></section>
    <nav class="tabbar"><button class="tab">Today</button><button class="tab">Events</button></nav>
    <dialog class="event-dialog"><section class="sheet sheet--with-tabbar"><button class="sheet__close icon-button">X</button><h1>Event</h1><div style="height:1200px">Details</div><button id="last-action">Apply</button></section></dialog>
  </main>`);
  for (const file of ["styles.css", "deslop.css", "safe-area.css"]) {
    await page.addStyleTag({ content: await readFile(new URL(`../frontend/src/${file}`, import.meta.url), "utf8") });
  }
  for (const [name, systemTop, contentTop, bottom] of [
    ["browser", 0, 0, 0], ["iphone-fullscreen", 59, 48, 34],
    ["android-fullscreen", 24, 56, 24], ["expanded", 0, 0, 0],
  ]) {
    await page.evaluate(([systemTop, contentTop, bottom]) => {
      const style = document.documentElement.style;
      style.setProperty("--tg-safe-area-inset-top", `${systemTop}px`);
      style.setProperty("--tg-content-safe-area-inset-top", `${contentTop}px`);
      style.setProperty("--tg-safe-area-inset-bottom", `${bottom}px`);
      window.scrollTo({ top: 0, behavior: "instant" });
    }, [systemTop, contentTop, bottom]);
    const geometry = await page.evaluate(() => {
      const rect = (selector) => document.querySelector(selector).getBoundingClientRect().toJSON();
      return { header: rect(".topbar"), logo: rect(".brand-lockup"), scan: rect(".scan"), tabs: rect(".tabbar") };
    });
    assert.ok(geometry.logo.top >= systemTop + contentTop + 8, name);
    assert.ok(geometry.scan.top >= systemTop + contentTop + 8, name);
    assert.ok(geometry.tabs.bottom <= 844 - bottom - 8, name);
    await page.evaluate(() => window.scrollTo({ top: 400, behavior: "instant" }));
    const sticky = await page.evaluate(() => ({
      header: document.querySelector(".topbar").getBoundingClientRect().bottom,
      switch: document.querySelector(".view-switch-sticky").getBoundingClientRect().top,
    }));
    assert.ok(sticky.switch >= sticky.header - 1, `${name}: sticky overlap`);
    await page.evaluate(() => document.querySelector("dialog").showModal());
    const sheet = await page.locator(".sheet").boundingBox();
    assert.ok(sheet.y >= systemTop + contentTop, `${name}: modal overlap`);
    await page.locator(".sheet").evaluate((element) => element.scrollTop = element.scrollHeight);
    const close = await page.locator(".sheet__close").boundingBox();
    assert.ok(close.y >= systemTop + contentTop, `${name}: close overlap`);
    await page.evaluate(() => document.querySelector("dialog").close());
    console.log(`${name}: safe header, sticky navigation, tabbar and dialog`);
  }
  await page.evaluate(() => {
    document.documentElement.style.setProperty("--tg-safe-area-inset-top", "59px");
    document.documentElement.style.setProperty("--tg-content-safe-area-inset-top", "48px");
    window.scrollTo({ top: 0, behavior: "instant" });
  });
  if (process.env.SCREENSHOT_PATH) await page.screenshot({ path: process.env.SCREENSHOT_PATH });
} finally { await browser.close(); }
