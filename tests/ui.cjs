// Run via python tests/browser.py so all writes belong to a temporary instance.
const { chromium } = require("playwright");
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const [base, out] = process.argv.slice(2);
assert.match(base, /^http:\/\/127\.0\.0\.1:\d+$/);
(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROMIUM_PATH || undefined,
  });
  try {
    const pg = await browser.newPage({
      viewport: { width: 1440, height: 1030 },
      acceptDownloads: true,
    });
    const errors = [];
    pg.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    pg.on("pageerror", (e) => errors.push(e.message));
    pg.setDefaultTimeout(10000);
    const click = (s) => pg.locator(s).first().click(),
      visible = (s) => pg.locator(s).first().waitFor(),
      sleep = (t) => pg.waitForTimeout(t);
    const save = async (selector, name) => {
      let [dl] = await Promise.all([
        pg.waitForEvent("download", { timeout: 60000 }),
        click(selector),
      ]);
      const tgt = path.join(out, name);
      await dl.saveAs(tgt);
      return tgt;
    };

    await pg.goto(base, { waitUntil: "networkidle", timeout: 25000 });
    await pg.evaluate(() => document.fonts.ready);
    await visible("#captions em");
    assert.match(await pg.locator("#words").innerText(), /Tranquility/);
    await click("#toggleDraft");
    assert.match(await pg.locator("#words").innerText(), /quality/);
    await click("#toggleDraft");
    await click("#why");
    await visible("#content .meter");
    await click("#x");
    await click("#sound");
    await click("#play");
    await sleep(750);
    assert.ok(
      await pg.evaluate(
        () => document.getElementById("video").currentTime > 118,
      ),
    );
    await click("#play");
    await pg.fill("#query", "moon landing");
    await pg.press("#query", "Enter");
    await visible("#clearSearch");
    assert.match(
      await pg.locator("#cards button").first().innerText(),
      /Eagle/,
    );
    await click("#clearSearch");
    await click("#edit");
    await click('[data-word="147"]');
    await pg.fill("#newWord", "HAS");
    await click("#wordform .accent");
    await click("#edit");
    await pg.selectOption("#aspect", "9:16");
    await click('[data-style="paper"]');
    await click('[data-style="signal"]');
    await pg.fill("#start", "111.65");
    await pg.press("#start", "Tab");
    await pg.fill("#end", "126.1");
    await pg.press("#end", "Tab");
    await click("#export");
    const srt = await save('[data-format="srt"]', "excerpt.srt");
    assert.match(fs.readFileSync(srt, "utf8"), /HAS/);
    await click("#x");
    await click("#revert");
    await click("#yes");
    await click("#export");
    const file = await save('[data-format="mp4"]', "excerpt.mp4");
    await click("#x");
    assert.ok(fs.statSync(file).size > 100000);
    console.log(
      "UI OK: playback, semantic search, word corrections, trim, aspect, MP4 & SRT",
    );
    await click("#upload");
    await pg.setInputFiles("#file", file);
    await click("#run");
    await pg.waitForFunction(
      () => document.querySelector("#project").textContent.includes("excerpt"),
      null,
      { timeout: 90000 },
    );
    await visible("#words button");
    console.log(
      "Imported and analyzed",
      await pg.locator("#words button").count(),
      "words",
    );
    await click("#library");
    await click('[aria-label="Delete excerpt.mp4"]');
    await click("#remove");
    await visible("[data-load=demo]");
    assert.equal(await pg.locator("[data-remove]").count(), 0);
    await click("#x");
    console.log("UI OK: fresh inference, library, deletion");
    for (const width of [320, 390, 768, 1024, 1366]) {
      await pg.setViewportSize({ width, height: 844 });
      await sleep(160);
      const diff = await pg.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      );
      assert.ok(diff <= 1, "Horizontal overflow at " + width + "px");
    }
    assert.deepEqual(errors, []);
    console.log(
      "No browser errors or horizontal overflow in five viewport sizes.",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
