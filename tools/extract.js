#!/usr/bin/env node
/* Step 1 of a recording run: find out exactly what the Listen player on immigranteconomist.com would read.

   usage: node tools/extract.js <folder with a copy of the website> <file to write> [window width]

   The website's own code decides what is read and what is skipped (assets/site.js there, the "Read or listen"
   block). This program does not repeat those rules. It serves the copy of the site on this machine, opens every
   page in a real browser (Chrome, with no window) and takes what the player itself worked out: the text, block
   by block, and its fingerprint. A recording is later filed under that fingerprint, so the player finds it.

   Nothing outside this machine is contacted: every request that is not for the local copy is refused. */
const fs = require('fs');
const path = require('path');
const http = require('http');
const { chromium } = require('playwright-core');

const [siteDir, outFile, widthArg] = process.argv.slice(2);
if (!siteDir || !outFile) { console.error('usage: node tools/extract.js <site folder> <output file> [window width]'); process.exit(2); }
const ROOT = path.resolve(siteDir);
const WIDTH = Number(widthArg) || 1280;
// Folders of the website's repository that are not published, or hold no pages.
const SKIP = new Set(['.git', '.github', 'node_modules', 'docs', 'qa', 'worker', 'research-pipeline', 'scripts', 'data', 'downloads']);
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json',
  '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.ico': 'image/x-icon', '.woff2': 'font/woff2', '.woff': 'font/woff', '.xml': 'application/xml' };

function pages(dir, found) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.name.startsWith('.') || entry.name.startsWith('_')) continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) { if (!SKIP.has(path.relative(ROOT, full).split(path.sep)[0])) pages(full, found); }
    else if (entry.name.endsWith('.html')) found.push(path.relative(ROOT, full).split(path.sep).join('/'));
  }
  return found;
}

const server = http.createServer((request, response) => {
  let name;
  try { name = decodeURIComponent(request.url.split('?')[0]); } catch (error) { name = '/'; }
  const file = path.join(ROOT, path.normalize(name));
  if (!file.startsWith(ROOT) || !fs.existsSync(file) || !fs.statSync(file).isFile()) { response.writeHead(404); response.end('not found'); return; }
  response.writeHead(200, { 'content-type': TYPES[path.extname(file).toLowerCase()] || 'application/octet-stream' });
  fs.createReadStream(file).pipe(response);
});

(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = 'http://127.0.0.1:' + server.address().port + '/';
  const browser = await chromium.launch({ executablePath: process.env.CHROME || '/usr/bin/google-chrome', args: ['--no-sandbox'] });
  const context = await browser.newContext({ viewport: { width: WIDTH, height: 900 } });
  await context.route('**/*', route => (route.request().url().startsWith(base) ? route.continue() : route.abort()));
  const found = [];
  const list = pages(ROOT, []).sort();
  for (const name of list) {
    const page = await context.newPage();
    try {
      await page.goto(base + name, { waitUntil: 'load', timeout: 60000 });
      const script = await page.evaluate(() => {
        const text = document.querySelector('main article.article-body, main article.lesson-body');
        return text && text.listenScript ? text.listenScript : null;
      });
      if (script && /^[0-9a-f]{16}$/.test(script.fingerprint) && Array.isArray(script.blocks) && script.blocks.length) {
        found.push({ page: name, fingerprint: script.fingerprint, title: script.blocks[0][0] === 't' ? script.blocks[0][1] : '',
          characters: script.blocks.reduce((sum, block) => sum + block[1].length, 0), blocks: script.blocks });
      }
    } catch (error) {
      // A page that only forwards the reader to another page goes away while it is being read. It has no text of its own.
      if (!/Execution context was destroyed|navigation/i.test(error.message)) {
        console.error('could not read ' + name + ': ' + error.message.split('\n')[0]);
        process.exitCode = 1;
      }
    }
    await page.close();
  }
  await browser.close();
  server.close();
  fs.writeFileSync(outFile, JSON.stringify({ width: WIDTH, pages: found }, null, 1) + '\n');
  const characters = found.reduce((sum, item) => sum + item.characters, 0);
  console.log(list.length + ' pages opened, ' + found.length + ' have text to read aloud (' + characters.toLocaleString('en') + ' characters)');
})().catch(error => { console.error(error); process.exit(1); });
