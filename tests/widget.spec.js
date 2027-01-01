const fs = require("fs");
const path = require("path");
const { test, expect } = require("@playwright/test");
const { AxeBuilder } = require("@axe-core/playwright");

const WIDGET = fs.readFileSync(path.join(__dirname, "../widget/hecm-calculator.html"), "utf8");
const FEED = /^https:\/\/raw\.githubusercontent\.com\//;
const NOW = "2026-12-02T22:00:00Z";
// Test data only: the same official values used in test_fetch_index.py.
const GOOD = {
  index: 4.58,
  week_ending: "2026-11-27",
  source: "test",
  fetched_at: "2026-12-02T21:30:00Z",
  prior_index: 4.59,
  prior_week_ending: "2026-11-20",
};
const UNAVAILABLE = "Today's rate is not available right now. Please call 800-806-7126.";
const UPDATING = "Today's rate is being updated. Please call 800-806-7126.";

// The site builder supplies the page around the widget, including the main landmark.
const HOST = `<!doctype html><html lang="en"><head><title>Test page</title>
<meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body><main><h1>Test page</h1>${WIDGET}</main></body></html>`;

async function open(page, feed, now = NOW) {
  await page.clock.setFixedTime(new Date(now));
  let requests = 0;
  await page.route("**/*", (route) => {
    const url = route.request().url();
    if (url === "https://site.test/") return route.fulfill({ contentType: "text/html", body: HOST });
    if (!FEED.test(url)) return route.fulfill({ contentType: "text/html", body: "<html lang=en><title>Calculator</title></html>" });
    requests += 1;
    return feed(route, requests);
  });
  await page.goto("https://site.test/");
  return () => requests;
}
const json = (body) => (route) => route.fulfill({ json: body, headers: { "access-control-allow-origin": "*" } });
const settled = (page) => page.evaluate(() => window.ARMC_CALC.ready);

async function expectHidden(page, message) {
  await expect(page.locator("#apr-line")).toHaveText(message);
  await expect(page.locator("#apr-line a")).toHaveAttribute("href", "tel:8008067126");
  await expect(page.locator("#rate-block")).not.toContainText("%");
}

test("shows the rate with the full disclosure, word for word", async ({ page }) => {
  await open(page, json(GOOD));
  await settled(page);
  const text = async (id) => page.locator("#" + id).textContent();
  expect(await text("apr-line")).toBe("Adjustable rate: 6.375% APR (interest portion)");
  expect(await text("rate-varies")).toBe("Variable rate. The rate can change monthly. The rate shown could change or not be available at commitment or closing. After closing, the rate changes monthly based on the index available 30 days before each change date. It can never go above the starting rate plus 5 percentage points.");
  expect(await text("rate-mip")).toBe("The APR (interest portion) includes only interest and no other costs. The FHA annual mortgage insurance premium is a separate 0.50% APR on the loan balance.");
  expect(await text("rate-max")).toBe("Maximum APR over the life of the loan: 11.375%.");
  expect(await text("rate-basis")).toBe("Based on the 1-year Treasury (CMT) weekly average of 4.58% (Federal Reserve H.15, week ending November 27, 2026) plus a 1.75% margin, rounded to the nearest 1/8%. As of December 2, 2026.");
  expect(await text("rate-margin-source")).toBe("Based on a monthly adjustable HECM with a 1.75% margin and a 5% lifetime cap from a wholesale lender rate sheet dated December 8, 2026. Margins vary by lender and product.");
  expect(await text("rate-costs")).toBe("Estimated costs to open the loan include FHA upfront mortgage insurance of 2% of your home value (for homes worth more than $1,249,125, the most it can be is $24,982.50), an origination fee of up to $6,000, and other closing costs we estimate at $6,000 to $12,000, usually added to your loan balance. A monthly servicing fee may apply.");
  await expect(page.locator("#last-updated")).toHaveText("December 2, 2026");
});

test("uses the 2027 FHA limit from January 1, Eastern time", async ({ page }) => {
  const feed = { ...GOOD, week_ending: "2026-12-25", fetched_at: "2026-12-31T22:30:00Z", prior_week_ending: "2026-12-18" };
  await open(page, json(feed), "2027-01-01T04:59:00Z");
  await settled(page);
  await expect(page.locator("#rate-costs")).toContainText("$1,249,125, the most it can be is $24,982.50)");
  await page.clock.setFixedTime(new Date("2027-01-01T05:01:00Z"));
  await page.evaluate(() => window.ARMC_CALC.loadIndex());
  await expect(page.locator("#rate-costs")).toContainText("$1,283,100, the most it can be is $25,662)");
});

const without = (key) => { const c = { ...GOOD }; delete c[key]; return c; };
const BAD = {
  "missing index": without("index"),
  "index as text": { ...GOOD, index: "4.58" },
  "null index": { ...GOOD, index: null },
  "index below the band": { ...GOOD, index: 0.49, prior_index: 0.49 },
  "index above the band": { ...GOOD, index: 10.01, prior_index: 10.01 },
  "missing prior week": without("prior_index"),
  "weekly move too large": { ...GOOD, prior_index: 4.07 },
  "impossible date": { ...GOOD, week_ending: "2026-11-31" },
  "missing fetched_at": without("fetched_at"),
  "week in the future": { ...GOOD, week_ending: "2026-12-04" },
  "fetched in the future": { ...GOOD, fetched_at: "2026-12-04T21:30:00Z" },
  "fetched before the week ended": { ...GOOD, fetched_at: "2026-11-25T21:30:00Z" },
  "not an object": [],
};
for (const [name, body] of Object.entries(BAD)) {
  test("hides the rate: " + name, async ({ page }) => {
    await open(page, json(body));
    await settled(page);
    await expectHidden(page, UNAVAILABLE);
    await expect(page.locator("#last-updated")).toHaveText("not available right now");
  });
}

test("shows day 14 and hides day 15", async ({ page }) => {
  await open(page, json({ ...GOOD, fetched_at: "2026-12-11T21:30:00Z" }), "2026-12-11T22:00:00Z");
  await settled(page);
  await expect(page.locator("#apr-line")).toContainText("6.375%");
  await page.clock.setFixedTime(new Date("2026-12-12T22:00:00Z"));
  await page.evaluate(() => window.ARMC_CALC.loadIndex());
  await expectHidden(page, UPDATING);
});

test("retries once, then shows the rate", async ({ page }) => {
  const requests = await open(page, (route, n) => (n === 1 ? route.abort() : json(GOOD)(route)));
  await settled(page);
  await expect(page.locator("#apr-line")).toContainText("6.375%");
  expect(requests()).toBe(2);
});

for (const [name, reply] of Object.entries({
  "server error": (route) => route.fulfill({ status: 503, headers: { "access-control-allow-origin": "*" }, body: "" }),
  "invalid JSON": (route) => route.fulfill({ headers: { "access-control-allow-origin": "*" }, body: '{"index": NaN}' }),
})) {
  test("stops after two tries and hides the rate: " + name, async ({ page }) => {
    const requests = await open(page, reply);
    await settled(page);
    await expectHidden(page, UNAVAILABLE);
    expect(requests()).toBe(2);
  });
}

test("a reply that never comes times out and hides the rate", async ({ page }) => {
  await open(page, () => {});
  await expect(page.locator("#apr-line")).toHaveText("Loading today's rate.");
  await expect(page.locator("#rate-block")).not.toHaveClass(/stale/);
  await expect(page.locator("#rate-basis")).toBeHidden();
  expect(await page.locator("#rate-block").innerText()).not.toContain("%");
  await expect(page.locator("#apr-line")).toHaveText(UNAVAILABLE, { timeout: 15000 });
});

for (const [name, feed] of Object.entries({ "rate shown": GOOD, "rate hidden": {} })) {
  test("no accessibility violations: " + name, async ({ page }) => {
    await open(page, json(feed));
    await settled(page);
    const { violations } = await new AxeBuilder({ page }).exclude("iframe").analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`)).toEqual([]);
    await expect(page.locator("main")).toHaveCount(1);
    await expect(page.getByRole("status")).toHaveText(feed === GOOD ? /6\.375%/ : UNAVAILABLE);
  });
}

// Two fonts of very different widths, so the result does not depend on the machine.
for (const font of ["sans-serif", "monospace"]) for (const width of [320, 375, 480, 768, 1280]) {
  test(`${width}px, ${font}: no sideways scroll and no jump when the rate arrives`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    let release;
    const held = new Promise((r) => { release = r; });
    await open(page, async (route) => { await held; await json(GOOD)(route); });
    await page.addStyleTag({ content: `#armc-hecm-calc { font-family: ${font} !important; }` });
    const top = () => page.locator("#jumbo-line").evaluate((el) => el.getBoundingClientRect().top + window.scrollY);
    const before = await top();
    release();
    await settled(page);
    const shift = (await top()) - before;
    console.log(`${width}px, ${font}: content below the rate moved ${Math.round(shift)}px`);
    expect(Math.abs(shift)).toBeLessThanOrEqual(30);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

test("the calculator iframe waits until it is near the screen", async ({ page }) => {
  await open(page, json(GOOD));
  await expect(page.locator("iframe")).toHaveAttribute("loading", "lazy");
});
