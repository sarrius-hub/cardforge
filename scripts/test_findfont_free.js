// Find font, "Free fonts only": with it on and no free font among the matches, the dialog says "No matching free fonts
// found." and the switch goes off; with a free match (or the switch off) the list shows as before.
// Needs a running copy and Playwright (/api/font-find is mocked):
//   SETUP_CODE=smoketest python3 -m uvicorn app.main:app --port 8799
//   node scripts/test_findfont_free.js http://localhost:8799
const {chromium} = require('playwright');
const URL = process.argv[2] || 'http://localhost:8799';
const PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==';
const fails = [];
const check = (label, ok) => { console.log((ok ? 'ok    ' : 'FAIL  ') + label); if (!ok) fails.push(label); };
const com = [{title: 'Paid', type: 'Commercial', site: 'x'}], free = {title: 'Gratis', type: 'Free', site: 'y'};
async function run(browser, size, freeOn, answer, shot) {
  const page = await browser.newPage({viewport: size}); const sent = [];
  await page.route('**/api/font-find', r => { sent.push(JSON.parse(r.request().postData() || '{}')); r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(answer)}); });
  await page.goto(URL); await page.waitForFunction(() => typeof findFont === 'function');
  await page.evaluate(p => findFont({picture: p}), PNG);
  await page.waitForFunction(() => document.querySelector('.ffind .ffpic img')?.complete);
  const sw = page.locator('.ffind input[role=switch]').first();
  if (freeOn) await sw.check();
  await page.locator('.ffind button.primary', {hasText: 'Find font'}).click();
  await page.waitForSelector('.ffres p, .ffres .ffrow');
  const out = {sent, on: await sw.isChecked(), txt: await page.locator('.ffres').innerText()};
  if (shot) await page.screenshot({path: shot});
  await page.close(); return out;
}
(async () => {
  const b = await chromium.launch();
  for (const [name, size] of [['desktop', {width: 1280, height: 800}], ['iphone', {width: 440, height: 763}]]) {
    let r = await run(b, size, true, com, `/tmp/ff-${name}.png`);
    check(`${name}: free on, only commercial -> message`, r.txt.includes('No matching free fonts found.'));
    check(`${name}: switch is off afterwards`, !r.on);
    check(`${name}: request carried free=true`, r.sent[0].free === true);
    r = await run(b, size, true, [free, ...com]);
    check(`${name}: free on with a free match -> list shown, switch stays on`, r.txt.includes('Gratis') && !r.txt.includes('No matching') && r.on);
    r = await run(b, size, false, com);
    check(`${name}: free off, commercial only -> list shown`, r.txt.includes('Paid') && !r.txt.includes('No matching'));
  }
  await b.close(); console.log(fails.length ? `\n${fails.length} failed` : '\nall passed'); process.exit(fails.length ? 1 : 0);
})();
