// Opt-in integration test. Creates one shared synthetic case, handoff and decision.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");
const url = process.argv[2];
const browsers = [];
const errors = [];
const note =
  "Compare the monitor window with the timestamp of the successful batch.";
const decision = "The batch wrote 40 rows. Correct the monitor window only.";
async function visit(role) {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM,
  });
  browsers.push(browser);
  const page = await browser.newPage({
    viewport: { width: 1450, height: 950 },
  });
  page.setDefaultTimeout(35000);
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(url);
  await page.click('[data-role="' + role + '"]');
  await page.waitForSelector('[data-act="refresh"]', { state: "attached" });
  return page;
}
async function shot(p, name) {
  if (!process.env.SCREENSHOTS) return;
  await p.evaluate(() => document.fonts.ready);
  await p.screenshot({
    path: process.env.SCREENSHOTS + "/" + name + ".png",
    fullPage: true,
  });
}
async function download(p) {
  const [d] = await Promise.all([
    p.waitForEvent("download"),
    p.click("[data-act=json]"),
  ]);
  return JSON.parse(fs.readFileSync(await d.path(), "utf8"));
}
async function run() {
  if (!url || process.argv[3] !== "--write-demo")
    throw Error(
      "Provide a shared test URL and --write-demo to record a public demonstration case.",
    );
  const [engineer, reviewer, admin] = await Promise.all(
    ["engineer", "reviewer", "admin"].map(visit),
  );
  await shot(engineer, "inbox");
  await engineer.locator("[data-act=run]").last().click();
  await engineer.selectOption("[name=scenario]", "monitor");
  await engineer.click("#run button");
  await engineer.waitForSelector("#handoff");
  const id = engineer.url().split("/").pop();
  assert.match(id, /^[0-9a-f]{32}$/);
  console.log("Created", id);
  await engineer.fill("#handoff textarea", note);
  await engineer.click("#handoff button");
  await engineer.locator("p").filter({ hasText: note }).first().waitFor();
  const link = '.case[href*="' + id + '"]';
  await reviewer.click("[data-act=refresh]");
  await reviewer.locator(link).click();
  await reviewer.locator("p").filter({ hasText: note }).first().waitFor();
  await reviewer.fill("#vote textarea", decision);
  await reviewer.click('[value="approve"]');
  await reviewer.locator("p").filter({ hasText: decision }).first().waitFor();
  console.log("Separate reviewer saved approval");
  await shot(reviewer, "review");
  await admin.click("[data-act=refresh]");
  await admin.click('#side a[href="#history"]');
  await admin.locator(link).click();
  await admin.reload();
  await admin.locator("p").filter({ hasText: decision }).first().waitFor();
  const c = await download(admin);
  assert.equal(c.case_id, id);
  assert.equal(c.handoff.text, note);
  assert.equal(c.history.length, 1);
  assert.equal(c.status, "approved");
  assert.equal(c.history[0].note, decision);
  assert.equal(await admin.locator("#vote,#handoff").count(), 0);
  console.log(
    "Admin reloaded shared case",
    c.number,
    c.report.usage.status,
    c.status,
    c.decision_storage,
  );
  await admin.click('#side .nav[href="#overview"]');
  await admin.waitForSelector(".matrix");
  await shot(admin, "admin");
  await engineer
    .locator("p")
    .filter({ hasText: decision })
    .first()
    .waitFor({ timeout: 48000 });
  assert.equal(await engineer.locator("#handoff").count(), 0);
  assert.deepEqual(errors, []);
  console.log("Original engineer automatically received decision. PASS");
}
run()
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  })
  .finally(() => Promise.all(browsers.map((b) => b.close())));
