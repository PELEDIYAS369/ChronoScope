// EXP-068: screenshots of web pages together with the words that are really on them.
// node scripts/page_truth.js OUT page1.html page2.html ...   -> OUT/<name>-<look>.png or .jpg, and .json with every visible word and its place
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');
const LOOKS = [
  { name: 'light14', css: 'body{background:#fff;color:#222;font:14px sans-serif}', scale: 1 },
  { name: 'dark13', css: 'body{background:#1a1a19;color:#ddd;font:13px sans-serif}a{color:#7ab}', scale: 1 },
  { name: 'serif16x2', css: 'body{background:#fdf6e3;color:#333;font:16px serif}', scale: 2 },
  { name: 'small11jpg', css: 'body{background:#fff;color:#555;font:11px sans-serif}', scale: 1, jpeg: 35 },
];
(async () => {
  const [out, ...pages] = process.argv.slice(2);
  const browser = await chromium.launch();
  for (const page of pages) for (const look of LOOKS) {
    const tab = await browser.newPage({ viewport: { width: 1100, height: 1500 }, deviceScaleFactor: look.scale });
    await tab.goto('file://' + path.resolve(page));
    await tab.addStyleTag({ content: look.css + ' img{display:none} table{border-collapse:collapse} td,th{border:1px solid #999;padding:4px}' });
    const words = await tab.evaluate((scale) => {
      const got = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let n = walk.nextNode(); n; n = walk.nextNode()) for (const m of n.data.matchAll(/\S+/g)) {
        const r = document.createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
        for (const b of [...r.getClientRects()].slice(0, 1)) if (b.width && b.bottom < innerHeight && r.getClientRects().length === 1)
          got.push([m[0], b.x * scale, b.y * scale, b.width * scale, b.height * scale]);
      }
      return got;
    }, look.scale);
    const to = path.join(out, path.basename(page, '.html') + '-' + look.name);
    await tab.screenshot(look.jpeg ? { path: to + '.jpg', type: 'jpeg', quality: look.jpeg } : { path: to + '.png' });
    fs.writeFileSync(to + '.json', JSON.stringify(words));
    await tab.close();
  }
  await browser.close();
})();
