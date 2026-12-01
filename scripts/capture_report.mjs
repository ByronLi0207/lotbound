#!/usr/bin/env node
// Capture the offline warehouse demo and check narrow layouts with a pinned browser.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const playwrightVersion = "1.66.0-alpha-2026-11-18";
const previewFontPackage = "inter-ui@4.1.1";
const previewFontHash = "693b77d4f32ee9b8bfc995589b5fad5e99adf2832738661f5402f9978429a8e3";
const captureInstall = "npm install --prefix build/playwright --no-save --no-package-lock " +
  `playwright@${playwrightVersion} ${previewFontPackage}`;
const project = dirname(dirname(fileURLToPath(import.meta.url)));
const require = createRequire(import.meta.url);
const defaultModule = join(project, "build/playwright/node_modules/playwright");
const playwrightPath = resolve(process.env.LOTBOUND_PLAYWRIGHT_DIR ?? defaultModule);
const [reportPath = join(project, "build/report.html"),
       outputPath = join(project, "build/report-captures"),
       comparisonPath,
       extra] = process.argv.slice(2);

assert.equal(
  extra, undefined,
  "Usage: node scripts/capture_report.mjs [report.html] [output-directory] [stress-comparison.html]",
);
process.env.PLAYWRIGHT_BROWSERS_PATH ??= join(project, "build/playwright-browsers");

let manifest;
try {
  manifest = require(join(playwrightPath, "package.json"));
} catch (error) {
  if (error.code !== "MODULE_NOT_FOUND") {
    throw error;
  }
  throw new Error(
    `Install the capture dependencies from the repository root with ${captureInstall}`,
    { cause: error },
  );
}
assert.equal(manifest.version, playwrightVersion, "Use the pinned Playwright version for this capture.");
const { chromium } = require(playwrightPath);

let previewFont;
try {
  previewFont = await readFile(join(dirname(playwrightPath), "inter-ui", "variable", "InterVariable.woff2"));
} catch (error) {
  if (error.code !== "ENOENT") {
    throw error;
  }
  throw new Error(`Install the pinned preview font with ${captureInstall}`, { cause: error });
}
assert.equal(
  createHash("sha256").update(previewFont).digest("hex"),
  previewFontHash,
  "The preview font must match the pinned Inter file.",
);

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
        cells: [...table.querySelectorAll("caption, th, td")].map((cell) => ({
          width: cell.clientWidth,
          scrollWidth: cell.scrollWidth,
        })),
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
    for (const [index, cell] of table.cells.entries()) {
      assert.ok(cell.scrollWidth <= cell.width, `Table cell ${index + 1} overflows at 320px (${state}).`);
    }
  }
}

async function checkStressReport(page, path) {
  await page.setContent(await readFile(path, "utf8"), { waitUntil: "load" });
  await page.evaluate(() => document.fonts.ready.then(() => true));
  await checkNarrowLayout(page, "custom comparison");
  const labels = await page.locator(".audit-tables caption .plan-label").allTextContents();
  assert.equal(labels.length, 2, "Both tables carry custom labels.");
  assert.ok(labels.every((label) => [...label].length === 64), "Both custom labels have 64 characters.");
  const ids = ["Plan A", "Plan B"];
  assert.deepEqual(await page.locator(".audit-tables caption .plan-id").allTextContents(), ids);
  assert.deepEqual(await page.locator(".card h2 .plan-id").allTextContents(), ids);
  assert.deepEqual(await page.locator(".decision-results .plan-id").allTextContents(), ids);
  const counts = await page.locator(".audit-tables td").allTextContents();
  assert.ok(counts.includes("1,000,000"), "The custom comparison exercises a seven-digit count.");
  assert.match(await page.locator(".badge").textContent(), /99\.9999999999% nominal confidence/);
  const thresholds = await page.locator(".edge-threshold strong").allTextContents();
  assert.deepEqual(thresholds, ["0.0000000001%", "0.0000000001%"]);
  console.log("Validated the 320px custom comparison, including every table cell.");
}

const html = await readFile(reportPath, "utf8");
const browser = await chromium.launch({
  headless: true,
  args: ["--disable-lcd-text", "--font-render-hinting=none"],
});
try {
  const page = await browser.newPage({
    viewport: { width: 880, height: 1200 },
    deviceScaleFactor: 1,
    colorScheme: "light",
    locale: "en-US",
    reducedMotion: "reduce",
    timezoneId: "UTC",
  });
  await page.route("**/*", (route) => route.abort());
  await page.setContent(html, { waitUntil: "load" });
  await page.evaluate(() => document.fonts.ready.then(() => true));

  const screenshot = { animations: "disabled", caret: "hide", scale: "css" };
  const coverage = page.getByRole("region", { name: "Coverage by stratum" });
  const returns = coverage.locator(".chart-row").filter({ hasText: "Returns" });
  assert.deepEqual(await returns.locator(".series-value").allTextContents(), ["0.2%", "2%"]);
  // The committed preview uses a fixed font. The mobile checks below use the report's own fonts.
  const previewStyle = await page.addStyleTag({ content: `
    @font-face {
      font-family: "LotBound Preview Inter";
      src: url("data:font/woff2;base64,${previewFont.toString("base64")}") format("woff2");
      font-style: normal;
      font-weight: 100 900;
    }
    :root { font-family: "LotBound Preview Inter"; font-optical-sizing: none; }
    .details { grid-template-columns: minmax(0, 1fr); }
    .details section[aria-labelledby="detail-heading"] { display: none; }
  ` });
  const loadedFaces = await page.evaluate(async () => {
    const fonts = await document.fonts.load('400 12px "LotBound Preview Inter"');
    await document.fonts.ready;
    return fonts.length;
  });
  assert.equal(loadedFaces, 1, "Chromium loaded the pinned preview font.");
  assert.ok(await page.locator(".supplemental").isVisible(), "The demo includes tolerance and reference cards.");
  const chart = await coverage.boundingBox();
  assert.ok(chart, "The demo includes its coverage chart.");
  const desktop = await page.screenshot({
    ...screenshot,
    clip: { x: 0, y: 0, width: 880, height: Math.ceil(chart.y + chart.height + 12) },
  });
  await previewStyle.evaluate((element) => element.remove());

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
  const mobile = await page.screenshot({ ...screenshot, fullPage: true });
  if (comparisonPath) {
    await checkStressReport(page, comparisonPath);
  }

  await mkdir(outputPath, { recursive: true });
  await Promise.all([
    writeFile(join(outputPath, "warehouse-report.png"), desktop),
    writeFile(join(outputPath, "warehouse-report-mobile.png"), mobile),
  ]);
  console.log(`Playwright ${playwrightVersion}, Chromium ${browser.version()}, preview font ${previewFontPackage}`);
  console.log("Captured the README preview with coverage and 320px mobile report. Both tables and the open reference fit.");
} finally {
  await browser.close();
}
