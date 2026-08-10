const path = require("path");

const playwrightModule = process.env.PLAYWRIGHT_MODULE;
if (!playwrightModule) throw new Error("PLAYWRIGHT_MODULE is required");
const { chromium } = require(playwrightModule);

const baseUrl = process.env.DASHBOARD_BASE_URL || "http://127.0.0.1:8012";
const caseKey = process.env.DASHBOARD_CASE_KEY || "CASE-60A270330252";
const username = process.env.DASHBOARD_USERNAME;
const password = process.env.DASHBOARD_PASSWORD;
const edgePath = process.env.EDGE_EXECUTABLE;
const outputDir = process.env.DASHBOARD_SCREENSHOT_DIR;

if (!username || !password || !edgePath || !outputDir) {
  throw new Error("Dashboard credentials, Edge path and screenshot directory are required");
}

async function login(page) {
  await page.goto(`${baseUrl}/app`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector("#login-username, [data-overview-root]", { timeout: 15000 });
  if (!(await page.locator("#login-username").count())) return;
  await page.locator("#login-username").fill(username);
  await page.locator("#login-password").fill(password);
  await page.locator('button[type="submit"]').click();
  await page.waitForSelector("[data-overview-root]", { timeout: 15000 });
}

async function openDecisionDetail(page) {
  await page.waitForSelector("[data-overview-root]", { timeout: 15000 });
  const target = page.locator("[data-overview-row]").filter({ hasText: caseKey }).first();
  if (await target.count()) {
    await target.click();
  } else {
    await page.locator("[data-overview-row]").first().click();
  }
  await page.waitForSelector("[data-decision-report]", { timeout: 15000 });
}

async function layoutSnapshot(page, name, width, height) {
  await page.setViewportSize({ width, height });
  await page.waitForTimeout(250);
  const measurements = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    scrollWidth: document.documentElement.scrollWidth,
    portfolioKpis: document.querySelectorAll(".overview-kpis").length,
    portfolioList: document.querySelectorAll(".overview-case-panel").length,
    report: document.querySelectorAll("[data-decision-report]").length,
    drawerHidden: document.querySelector("[data-decision-detail-drawer]")?.hidden,
    layoutColumns: getComputedStyle(document.querySelector(".decision-report__layout")).gridTemplateColumns,
    recommendationWidth: Math.round(document.querySelector(".decision-report__recommendation")?.getBoundingClientRect().width || 0),
    chartWidth: Math.round(document.querySelector(".decision-report__chart-wrap")?.getBoundingClientRect().width || 0),
    scoreText: document.querySelector(".decision-report__score-summary")?.innerText || "",
  }));
  await page.screenshot({ path: path.join(outputDir, `${name}.png`), fullPage: true });
  if (measurements.scrollWidth > measurements.viewport + 1) {
    throw new Error(`${name}: horizontal overflow ${measurements.scrollWidth} > ${measurements.viewport}`);
  }
  if (measurements.portfolioKpis || measurements.portfolioList || measurements.report !== 1) {
    throw new Error(`${name}: portfolio/detail hierarchy is incorrect`);
  }
  return measurements;
}

(async () => {
  const browser = await chromium.launch({ executablePath: edgePath, headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, locale: "vi-VN" });
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await login(page);
  await openDecisionDetail(page);

  const results = {};
  results.desktop = await layoutSnapshot(page, "decision-desktop-1440", 1440, 1000);
  if (results.desktop.layoutColumns.trim().split(/\s+/).length < 2) {
    throw new Error("decision-desktop-1440: action rail should remain beside the report");
  }

  await page.locator('[data-decision-detail="score"]').first().click();
  await page.waitForSelector('[data-decision-detail-panel="score"]:not([hidden])');
  results.scoreDrawer = await page.evaluate(() => ({
    drawerVisible: !document.querySelector("[data-decision-detail-drawer]")?.hidden,
    scorecardVisible: !document.querySelector('[data-decision-detail-panel="score"]')?.hidden,
    ruleCount: document.querySelectorAll('[data-decision-detail-panel="score"] .decision-report__rule-table article').length,
  }));
  await page.screenshot({ path: path.join(outputDir, "decision-score-drawer.png"), fullPage: false });
  await page.locator("[data-decision-detail-close]").click();

  await page.locator('[data-decision-detail="report"]').click();
  await page.waitForSelector('[data-decision-detail-panel="report"]:not([hidden])');
  results.reportDrawer = await page.evaluate(() => ({
    drawerVisible: !document.querySelector("[data-decision-detail-drawer]")?.hidden,
    reportVisible: !document.querySelector('[data-decision-detail-panel="report"]')?.hidden,
    executiveRationaleLength: document.querySelector(".decision-report__executive-rationale")?.textContent?.trim().length || 0,
  }));
  if (!results.reportDrawer.executiveRationaleLength) {
    throw new Error("Decision report drawer lost the executive rationale");
  }
  await page.screenshot({ path: path.join(outputDir, "decision-report-drawer.png"), fullPage: false });
  await page.locator("[data-decision-detail-close]").click();

  await page.locator('[data-decision-detail="artifact:finance"]').first().click();
  await page.waitForSelector('[data-decision-detail-panel="artifact:finance"]:not([hidden])');
  await page.locator('[data-decision-artifact-tabs] [data-decision-detail="artifact:risk"]').click();
  await page.waitForSelector('[data-decision-detail-panel="artifact:risk"]:not([hidden])');
  await page.locator('[data-decision-artifact-tabs] [data-decision-detail="artifact:decision"]').click();
  await page.waitForSelector('[data-decision-detail-panel="artifact:decision"]:not([hidden])');
  results.artifactInspector = await page.evaluate(() => ({
    tabCount: document.querySelectorAll("[data-decision-artifact-tabs] [role=tab]").length,
    selectedTab: document.querySelector("[data-decision-artifact-tabs] [aria-selected=true]")?.textContent?.trim() || "",
    visiblePanels: document.querySelectorAll("[data-decision-detail-panel]:not([hidden])").length,
    decisionSummaryLength: document.querySelector('[data-decision-detail-panel="artifact:decision"]')?.textContent?.trim().length || 0,
  }));
  if (
    results.artifactInspector.tabCount !== 3
    || results.artifactInspector.visiblePanels !== 1
    || !results.artifactInspector.decisionSummaryLength
  ) {
    throw new Error("Artifact Inspector did not preserve its three-tab contract");
  }
  await page.screenshot({ path: path.join(outputDir, "decision-artifact-inspector.png"), fullPage: false });
  await page.locator("[data-decision-detail-close]").click();

  results.compact = await layoutSnapshot(page, "decision-compact-1100", 1100, 900);
  results.tablet = await layoutSnapshot(page, "decision-tablet-768", 768, 1024);
  results.mobile = await layoutSnapshot(page, "decision-mobile-390", 390, 844);

  await page.locator("[data-overview-back]").click();
  await page.waitForSelector(".overview-case-panel");
  results.backToPortfolio = await page.evaluate(() => ({
    caseList: document.querySelectorAll(".overview-case-panel").length,
    report: document.querySelectorAll("[data-decision-report]").length,
  }));
  results.pageErrors = pageErrors;

  await browser.close();
  process.stdout.write(JSON.stringify(results, null, 2));
})().catch((error) => {
  console.error(error.stack || error.message);
  process.exit(1);
});
