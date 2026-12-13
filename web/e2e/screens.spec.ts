import { expect, test, type Page } from "@playwright/test";

const SCREENS = [
  ["Overview", "/"],
  ["Merchant liability", "/merchant-liability"],
  ["Capital book", "/capital"],
  ["Receivables", "/receivables"],
  ["Counterparties", "/counterparties"],
  ["Scenarios", "/scenarios"],
  ["Overlays", "/overlays"],
  ["Stress lab", "/stress"],
  ["Reconciliation", "/reconciliation"],
  ["Model monitoring", "/monitoring"],
] as const;

async function actAs(page: Page, user: string) {
  await page.getByLabel("acting user").selectOption(user);
  await loaded(page);
}

async function loaded(page: Page) {
  await expect(page.getByText("Loading…")).toHaveCount(0, { timeout: 30_000 });
  await expect(page.getByRole("alert")).toHaveCount(0);
}

test("total ECL to one merchant's waterfall in three clicks or fewer", async ({ page }) => {
  await page.goto("/#/");
  await loaded(page);
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  // click 1: the merchant liability class in the ECL-by-class table
  await page.getByTestId("ecl-by-class").getByText("Merchant potential liability (economic)").click();
  await loaded(page);
  await expect(page.getByRole("heading", { name: "Merchant liability" })).toBeVisible();
  // click 2: the largest name in the top 50
  await page.getByTestId("top50").locator("tbody tr").first().getByRole("link").first().click();
  await loaded(page);
  await expect(page.getByText("Gross-to-net exposure at default (base scenario, €m)")).toBeVisible();
  await expect(page.getByRole("img", { name: "Gross to net exposure waterfall" })).toBeVisible();
  await expect(page.getByTestId("waterfall-caption")).toContainText("= net");
});

test("each of the ten screens renders", async ({ page }) => {
  for (const [name, path] of SCREENS) {
    await page.goto(`/#${path}`);
    await loaded(page);
    await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
  }
});

test("every number on every screen links back to its run", async ({ page }) => {
  for (const [, path] of SCREENS) {
    await page.goto(`/#${path}`);
    await loaded(page);
    const runId = await page.locator("header [data-run-id]").first().getAttribute("data-run-id");
    expect(runId, path).toMatch(/^run-/);
    const unlinked = await page.evaluate(() => {
      const money = /[€$]\s?\d/;
      const out: string[] = [];
      const walker = document.createTreeWalker(document.querySelector("main")!, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        const el = n.parentElement!;
        if (!money.test(n.textContent ?? "")) continue;
        if (el.closest("[role=img], select, option, label")) continue; // chart graphics and inputs
        if (!el.closest("a[data-run-id]")) out.push((n.textContent ?? "").trim());
      }
      return out;
    });
    expect(unlinked, `unlinked amounts on ${path}`).toEqual([]);
    const ids = await page.locator("main a[data-run-id]").evaluateAll((as) =>
      [...new Set(as.map((a) => a.getAttribute("data-run-id")))]);
    // amounts come from the page's run, or (stress lab) from the replay record
    expect(ids, path).toContain(runId);
    for (const id of ids) expect(id === runId || /^replay-/.test(id ?? ""), `${path}: ${id}`).toBe(true);
  }
});

test("a number opens the lineage of its run", async ({ page }) => {
  await page.goto("/#/");
  await loaded(page);
  const first = page.locator("main a[data-run-id]").first();
  const runId = await first.getAttribute("data-run-id");
  await first.click();
  await expect(page.getByRole("heading", { name: "Run lineage" })).toBeVisible();
  await expect(page.getByTestId("lineage")).toContainText(runId!);
  await expect(page.getByTestId("lineage")).toContainText("Parameter set hash");
});

test("USD is presentation only, at the run's rate", async ({ page }) => {
  await page.goto("/#/");
  await loaded(page);
  await page.getByRole("button", { name: "EUR" }).click(); // USD is the default
  const tile = page.locator("main a.num[data-run-id]").first();
  const eur = await tile.textContent();
  await page.getByRole("button", { name: "USD" }).click();
  const usd = await tile.textContent();
  expect(eur).toMatch(/^€/);
  expect(usd).toMatch(/^\$/);
  const n = (s: string | null) => Number((s ?? "").replace(/[^\d.]/g, ""));
  expect(n(usd) / n(eur)).toBeCloseTo(1.15, 1);
});

test("drill from Capital stage tile to stage-filtered exposures and on to a merchant", async ({ page }) => {
  await page.goto("/#/capital");
  await loaded(page);
  await page.getByText("Stage 3: lifetime ECL").click();
  await loaded(page);
  await expect(page.getByRole("heading", { name: "Capital (merchant cash advances)" })).toBeVisible();
  await page.getByTestId("class-exposures").locator("tbody tr").first().getByRole("link").first().click();
  await loaded(page);
  await expect(page.getByText("Other exposures to this merchant (IFRS 9)")).toBeVisible();
});

test("H1 2026 replay shows the model provisioning before write-off", async ({ page }) => {
  await page.goto("/#/stress");
  await loaded(page);
  const summary = page.getByTestId("replay-summary");
  await expect(summary).toContainText("Baseline charge per half");
  await expect(summary).toContainText("within 5%");
  await expect(page.getByText("half provisioned by")).toContainText("2026-02-28");
  await page.getByTestId("replay-summary").locator("a[data-run-id]").first().click();
  await expect(page.getByTestId("replay-lineage")).toContainText("Parameter set hash");
});

test("monitoring shows discrimination, calibration, stability, backtest and sensitivity", async ({ page }) => {
  await page.goto("/#/monitoring");
  await loaded(page);
  for (const id of ["discrimination", "calibration", "stability", "backtest", "sensitivity"]) {
    await expect(page.getByTestId(id)).toBeVisible();
  }
});

test("a sector shock runs from the stress lab and is measured against own funds", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/#/stress");
  await loaded(page);
  await actAs(page, "analyst_a");
  await page.getByRole("button", { name: "Run stress" }).click();
  await expect(page.getByTestId("stress-result")).toContainText("Extra loss as share of own funds", { timeout: 90_000 });
});

test("roles: viewers read, analysts export, approvers approve", async ({ page }) => {
  await page.goto("/#/");
  await loaded(page);
  await actAs(page, "viewer");
  await expect(page.getByRole("group", { name: "Export" })).toHaveCount(0);
  await actAs(page, "analyst_a");
  const download = page.waitForEvent("download");
  await page.getByRole("group", { name: "Export" }).getByRole("button", { name: "xlsx" }).click();
  expect((await download).suggestedFilename()).toMatch(/^run-.*\.xlsx$/);
  await page.goto("/#/overlays");
  await loaded(page);
  await expect(page.getByText("Propose an overlay (you will be the owner)")).toBeVisible();
  await actAs(page, "credit_committee");
  await expect(page.getByText("You can approve or reject overlays proposed by others.")).toBeVisible();
  await expect(page.getByText("Propose an overlay (you will be the owner)")).toHaveCount(0);
  await actAs(page, "viewer");
});

test("the audit log verifies its chain and shows the export", async ({ page }) => {
  await page.goto("/#/audit");
  await loaded(page);
  await expect(page.getByTestId("chain-status")).toContainText("Chain intact");
  await expect(page.getByTestId("audit-events")).toContainText("export");
});

test("model documentation renders with the run's parameters", async ({ page }) => {
  await page.goto("/#/documentation");
  await loaded(page);
  await expect(page.getByTestId("model-docs")).toContainText("Hybrid expected credit loss model");
  await expect(page.getByTestId("doc-parameters")).toContainText("scenario_weights");
});
