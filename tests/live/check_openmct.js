// Opens an Open MCT page with the ChronoScope plugin in Chromium and prints what each view shows, as JSON.
// Started by check_servers.py openmct.   node tests/live/check_openmct.js http://127.0.0.1:8080/index.html
const { chromium } = require('playwright');

(async () => {
  const page_url = process.argv[2];
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1500, height: 900 } });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const out = { errors };
  for (const key of ['answers', 'fleet']) {
    await page.goto(`${page_url}#/browse/chronoscope:root/chronoscope:${key}`);
    await page.waitForFunction(() => {
      const t = document.body.innerText;
      return t.includes('ChronoScope answered') || t.includes('Failed to fetch') || document.querySelectorAll('table tr').length > 1;
    }, null, { timeout: 30000 }).catch(() => {});
    out[key] = {
      rows: await page.$$eval('table tr', trs => trs.slice(1).map(t => [...t.cells].map(c => c.textContent))),
      standing_out: await page.$$eval('tr[data-stands-out]', t => t.length),
      text: (await page.innerText('body')).slice(0, 2000),
    };
  }
  console.log(JSON.stringify(out));
  await browser.close();
})();
