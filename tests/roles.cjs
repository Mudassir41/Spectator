// Optional browser smoke test. Uses an isolated profile, synthetic cases and demo votes.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");

const url = process.argv[2] || "http://127.0.0.1:8051/";
const screenshots = process.env.SCREENSHOTS;
const engineerNote = "Compare the monitor window with the batch timestamp.";
const decisionNote = "The evidence supports correcting only the monitor.";

async function check(browser) {
  const context = await browser.newContext({
    viewport: { width: 1400, height: 920 },
  });
  const page = await context.newPage();
  const errors = [];
  const requests = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    if (r.url().endsWith("/api/lab") && r.method() === "POST")
      requests.push([r.headers()["x-spectator-role"], r.postDataJSON()]);
  });
  page.setDefaultTimeout(10000);
  const count = (selector) => page.locator(selector).count();
  const visible = (selector) =>
    page.locator(selector).first().waitFor({ timeout: 35000 });
  const choose = async (role) => {
    await page.click('[data-role="' + role + '"]');
    await visible('[data-act="switch-role"]');
  };
  const switchRole = async (role) => {
    await page.locator('[data-act="switch-role"]:visible').first().click();
    await visible('[data-role="engineer"]');
    assert.equal(await count("#vote, #run, .case"), 0);
    await choose(role);
  };
  const shot = async (name) => {
    if (!screenshots) return;
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({
      path: screenshots + "/" + name + ".png",
      fullPage: true,
    });
  };
  const exportFile = async (format) => {
    const [file] = await Promise.all([
      page.waitForEvent("download"),
      page.click('[data-act="' + format + '"]'),
    ]);
    return fs.readFileSync(await file.path(), "utf8");
  };
  await page.goto(url);
  await visible('[data-role="engineer"]');
  assert.equal(await count("[data-role]"), 3);
  assert.equal(await count("input, #vote, .case"), 0);
  await shot("welcome");
  await choose("engineer");
  await visible(".case");
  assert.equal(await count(".case"), 6);
  assert.equal(await count('a[href="#queue"],a[href="#admin"]'), 0);
  await shot("engineer");
  await page.reload();
  await visible(".case");
  const withheld = await page.locator(".case").nth(4).getAttribute("href");
  await page.locator('[data-act="run"]:visible').last().click();
  await page.selectOption('[name="scenario"]', "monitor");
  await page.click("#run button");
  await visible(".step");
  assert.ok(
    requests.some(
      ([role, body]) => role === "engineer" && body.scenario === "monitor",
    ),
  );
  await page.click('[data-tab="Review"]');
  assert.equal(await count("#vote"), 0);
  await page.fill("#handoff textarea", engineerNote);
  await page.locator("form:has(textarea) button").first().click();
  await page.getByText(engineerNote, { exact: false }).first().waitFor();
  const run = JSON.parse(await exportFile("json"));
  assert.ok(JSON.stringify(run).includes(engineerNote));
  assert.equal(run.status, "pending");
  console.log("Engineer", run.report.usage.status, run.report.usage.tools);
  await switchRole("reviewer");
  await visible(".case");
  assert.equal(await count(".case"), 5);
  assert.equal(await count('[data-act="run"],a[href="#admin"]'), 0);
  await shot("queue");
  await page.locator('.case[href*="' + run.case_id + '"]').click();
  await visible("#vote");
  assert.equal(await count('[name="reviewer"]'), 0);
  await page.getByText(engineerNote, { exact: false }).first().waitFor();
  await page.click('[value="approve"]');
  assert.equal(await count("#vote"), 1);
  await shot("review");
  await page.fill('#vote [name="note"]', decisionNote);
  await page.click('[value="approve"]');
  await page.getByText(decisionNote, { exact: false }).first().waitFor();
  assert.equal(await count("#vote"), 0);
  const voted = JSON.parse(await exportFile("json"));
  assert.equal(voted.status, "approved");
  assert.equal(voted.history.length, 1);
  assert.match(voted.history[0].reviewer, /reviewer/i);
  const text = await exportFile("text");
  for (const note of [engineerNote, decisionNote])
    assert.ok(text.includes(note));
  await page.goto(url + withheld);
  await visible(".deny");
  await page.waitForFunction(() => !document.querySelector(".identity"));
  assert.equal(await count("#vote,.identity,[data-act=run]"), 0);
  await page.goto(url + withheld.replace("#inbox/", "#queue/"));
  await page.getByText("This case is outside the Reviewer view.").waitFor();
  assert.equal(await count("#vote,.identity"), 0);
  console.log("Reviewer", voted.status, "and both exports passed");
  await switchRole("admin");
  await visible("table.matrix");
  await shot("admin");
  assert.equal(await count('[data-act="run"],#vote'), 0);
  await page.locator('#side .nav[href="#history"]').click();
  await visible(".case");
  assert.equal(await count(".case"), 1);
  await page.locator(".case").first().click();
  await page.getByText(decisionNote, { exact: false }).first().waitFor();
  assert.equal(await count('textarea,#vote,[data-act="run"]'), 0);
  await page.reload();
  await page.getByText(decisionNote, { exact: false }).first().waitFor();
  console.log("Admin read-only history passed");
  const mobile = await browser.newPage({
    viewport: { width: 390, height: 844 },
  });
  await mobile.goto(url);
  await mobile.locator('[data-role="admin"]').waitFor();
  if (screenshots)
    await mobile.screenshot({
      path: screenshots + "/mobile.png",
      fullPage: true,
    });
  await mobile.click('[data-role="admin"]');
  await mobile.locator("h1").first().waitFor({ timeout: 35000 });
  await mobile
    .locator('[data-act="switch-role"]')
    .first()
    .waitFor({ timeout: 35000 });
  await mobile.locator("table.matrix").waitFor();
  if (screenshots)
    await mobile.screenshot({
      path: screenshots + "/mobile-admin.png",
      fullPage: true,
    });
  assert.ok(
    await mobile.evaluate(() => document.body.scrollWidth <= innerWidth),
  );
  assert.deepEqual(errors, []);
  console.log("Mobile and console checks passed");
}

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM,
  });
  try {
    await check(browser);
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
