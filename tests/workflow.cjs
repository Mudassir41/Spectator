// This opt-in integration test writes a high-severity case to a shared test deployment.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");
const url = process.argv[2];
const browserOptions = { executablePath: process.env.CHROMIUM };
const errors = [];
const shots = process.env.SCREENSHOTS;
let browser;
async function open(role) {
  const p = await browser.newPage({ viewport: { width: 1440, height: 960 } });
  p.on("pageerror", (e) => errors.push(e.message));
  p.setDefaultTimeout(20000);
  await p.goto(url);
  await p.click('[data-role="' + role + '"]');
  await p.waitForSelector('[data-act="refresh"]');
  return p;
}
async function shot(p, name) {
  if (!shots) return;
  await p.evaluate(() => document.fonts.ready);
  await p.screenshot({ path: shots + "/" + name + ".png", fullPage: true });
}
async function fetchFile(p, selector) {
  const [file] = await Promise.all([
    p.waitForEvent("download"),
    p.click(selector),
  ]);
  return JSON.parse(fs.readFileSync(await file.path(), "utf8"));
}
async function save(p, button, action) {
  const [response] = await Promise.all([
    p.waitForResponse(
      (r) =>
        r.url().endsWith("/api/lab") &&
        r.request().method() === "POST" &&
        (r.request().postDataJSON().action ||
          r.request().postDataJSON().decision?.action) === action,
    ),
    p.click(button),
  ]);
  assert.equal(response.status(), 200, action);
  await p
    .locator(".audit li")
    .filter({ hasText: new RegExp(action.replace("_", " "), "i") })
    .first()
    .waitFor({ timeout: 3500 })
    .catch(() => {});
}
async function run() {
  if (!url || process.argv[3] !== "--write-demo")
    throw Error("Provide a shared test URL and --write-demo");
  browser = await chromium.launch(browserOptions);
  const e = await open("engineer");
  await e.locator('[data-act="run"]').last().click();
  await e.selectOption("[name=scenario]", "schema");
  await e.click("#run button");
  await e.waitForSelector("#assign");
  const id = e.url().split("/").pop();
  console.log("Created case", id);
  const queue = '.case[href*="' + id + '"]';
  await e.selectOption("#assign select", "Demo reviewer");
  await save(e, "#assign button", "assign");
  await e.locator(".audit li").nth(1).waitFor();
  await e.fill(
    "#escalate textarea",
    "Review the upstream contract before the next batch.",
  );
  await save(e, "#escalate button", "escalate");
  await e.locator(".audit li").nth(2).waitFor();
  const a = await open("reviewer");
  await shot(a, "queue");
  await a.click(queue);
  assert.equal(await a.locator("#vote").count(), 0);
  await a.selectOption("#seat", "Review lead");
  await a.fill("#vote textarea", "Confirm compatible weight units.");
  await save(a, "#vote [value=send_back]", "send_back");
  await a.waitForSelector("#vote", { state: "detached" });
  await e.reload();
  await e.fill(
    "#resubmit textarea",
    "Confirm both fields use kilograms before updating the mapping.",
  );
  await save(e, "#resubmit button", "resubmit");
  await e.waitForSelector("#assign");
  await a.reload();
  await a.selectOption("#seat", "Demo reviewer");
  await a.fill("#vote textarea", "The proposed checks cover the units.");
  await save(a, "#vote [value=approve]", "approve");
  await a.locator(".audit li").nth(5).waitFor();
  assert.equal(await a.locator("#vote").count(), 0);
  await shot(a, "first-approval");
  const b = await open("reviewer");
  await b.click(queue);
  await b.selectOption("#seat", "Review lead");
  await b.fill("#vote textarea", "Validation and rollback checked.");
  await save(b, "#vote [value=approve]", "approve");
  await b.locator(".audit li").nth(6).waitFor();
  const record = await fetchFile(b, "[data-act=json]");
  assert.equal(record.status, "approved");
  assert.equal(record.revision, 2);
  assert.deepEqual(record.flow.approvals, ["Demo reviewer", "Review lead"]);
  assert.deepEqual(
    record.flow.events.map((e) => e.action),
    [
      "created",
      "assign",
      "escalate",
      "send_back",
      "resubmit",
      "approve",
      "approve",
    ],
  );
  const admin = await open("admin");
  await shot(admin, "admin");
  const audit = await fetchFile(admin, '[data-act="audit-export"]');
  assert.equal(audit.events.filter((e) => e.case_id === id).length, 7);
  await admin.selectOption("#audit-action", "approve");
  const filtered = await fetchFile(admin, '[data-act="audit-export"]');
  assert.equal(filtered.events.filter((e) => e.case_id === id).length, 2);
  assert.ok(filtered.events.every((e) => e.action === "approve"));
  await admin.setViewportSize({ width: 390, height: 844 });
  await shot(admin, "admin-mobile");
  assert.ok(
    await admin.evaluate(() => document.body.scrollWidth <= innerWidth),
  );
  assert.deepEqual(errors, []);
  console.log(
    "PASS",
    record.number,
    record.status,
    record.revision,
    record.flow.approvals,
    record.report.usage.status,
  );
}
run()
  .catch((err) => {
    console.error(err);
    process.exitCode = 1;
  })
  .finally(() => browser?.close());
