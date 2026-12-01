#!/usr/bin/env node
// Render the offline warehouse demo with a pinned browser and check the narrow layout.
import assert from "node:assert/strict";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const playwrightVersion = "1.66.0-alpha-2026-11-18";
const project = dirname(dirname(fileURLToPath(import.meta.url)));
const require = createRequire(import.meta.url);
const defaultModule = join(project, "build/playwright/node_modules/playwright");
const playwrightPath = resolve(process.env.LOTBOUND_PLAYWRIGHT_DIR ?? defaultModule);
const [reportPath = join(project, "build/report.html"),
       outputPath = join(project, "build/report-captures"),
       extra] = process.argv.slice(2);

assert.equal(extra, undefined, "Usage: node scripts/capture_report.mjs [report.html] [output-directory]");
process.env.PLAYWRIGHT_BROWSERS_PATH ??= join(project, "build/playwright-browsers");

let manifest;
try {
  manifest = require(join(playwrightPath, "package.json"));
} catch (error) {
  if (error.code !== "MODULE_NOT_FOUND") {
    throw error;
  }
  throw new Error(
    "Install the capture dependency from the repository root with " +
    `npm install --prefix build/playwright --no-save --no-package-lock playwright@${playwrightVersion}`,
    { cause: error },
  );
}
assert.equal(manifest.version, playwrightVersion, "Use the pinned Playwright version for this capture.");
const { chromium } = require(playwrightPath);

async function checkNarrowLayout(page, state) {
  const layout = await page.evaluate(() => ({
    pageWidth: document.documentElement.scrollWidth,
    tables: [...document.querySelectorAll(".audit-tables table")].map((table) => {
      const rectangle = table.getBoundingClientRect();
      return {
        left: rectangle.left,
        right: rectangle.right,
        top: rectangle.top,
        bottom: rectangle.bottom,
        width: table.clientWidth,
        scrollWidth: table.scrollWidth,
      };
    }),
  }));
  assert.equal(layout.pageWidth, 320, `The page overflows at 320px (${state}).`);
  assert.equal(layout.tables.length, 2, "The report contains both plan tables.");
  const [uneven, proportional] = layout.tables;
  assert.ok(proportional.top >= uneven.bottom, "Plan tables stack in reading order at 320px.");
  for (const table of layout.tables) {
    assert.ok(table.left >= 0 && table.right <= 320, `A table exceeds the viewport (${state}).`);
    assert.equal(table.scrollWidth, table.width, `A table overflows at 320px (${state}).`);
  }
}

const html = await readFile(reportPath, "utf8");
const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage({
    viewport: { width: 1200, height: 950 },
    deviceScaleFactor: 1,
    colorScheme: "light",
    locale: "en-US",
    reducedMotion: "reduce",
    timezoneId: "UTC",
  });
  await page.route("**/*", (route) => route.abort());
  await page.setContent(html, { waitUntil: "load" });
  await page.evaluate(() => document.fonts.ready.then(() => true));

  const screenshot = { fullPage: true, animations: "disabled", caret: "hide", scale: "css" };
  const desktop = await page.screenshot(screenshot);

  await page.setViewportSize({ width: 320, height: 844 });
  for (const name of ["Uneven", "Proportional"]) {
    assert.ok(await page.getByRole("table", { name, exact: true }).isVisible(), `${name} table is visible.`);
  }
  const baseline = page.getByRole("region", { name: "Simple random sample reference" });
  assert.ok(await baseline.getByText("147 exceptions", { exact: true }).isVisible(), "The SRS reference bound is visible.");
  await checkNarrowLayout(page, "reference closed");

  await baseline.getByText("Reference CSV", { exact: true }).click();
  const csv = baseline.locator("pre");
  assert.ok(await csv.isVisible(), "The reference CSV expands.");
  assert.equal(
    (await csv.textContent()).trim(),
    "stratum,population,sample,exceptions\nWhole lot,10000,200,0",
  );
  await checkNarrowLayout(page, "reference open");
  await page.evaluate(() => window.scrollTo(0, 0));
  const mobile = await page.screenshot(screenshot);

  await mkdir(outputPath, { recursive: true });
  await Promise.all([
    writeFile(join(outputPath, "warehouse-report.png"), desktop),
    writeFile(join(outputPath, "warehouse-report-mobile.png"), mobile),
  ]);
  console.log(`Playwright ${playwrightVersion}, Chromium ${browser.version()}`);
  console.log("Captured desktop and 320px mobile PNGs. Both plan tables and the open reference fit.");
} finally {
  await browser.close();
}
