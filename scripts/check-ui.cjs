// Run with local Playwright installed, or set PLAYWRIGHT_MODULE to its installed path.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '..');
const evidence = path.join(root, 'evidence');
const build = path.join(root, 'build');
const address = process.argv[2] || pathToFileURL(path.join(root, 'site', 'index.html')).href;
const date = new Date('2026-12-01T10:00:00+08:00');
const viewports = { desktop: { width: 1440, height: 1000 }, mobile: { width: 390, height: 844 } };

async function inspect(browser, url, viewport, filename, checkControls, fixed = true) {
  const page = await browser.newPage({ viewport, locale: 'zh-CN', isMobile: viewport.width < 500, hasTouch: viewport.width < 500 });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  if (fixed) await page.clock.setFixedTime(date);
  await page.goto(url, { waitUntil: 'load', timeout: 30_000 });
  let loaded = false;
  if (checkControls) {
    await page.locator('.contest').first().waitFor();
    loaded = true;
  } else {
    await page.getByRole('heading', { level: 1, name: '深院竞赛雷达' }).waitFor();
    assert.equal(await page.locator('article').count(), 2);
  }
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, filename + ': horizontal overflow');
  await page.screenshot({ path: path.join(evidence, filename), animations: 'disabled' });
  if (loaded) {
    const search = page.getByRole('searchbox', { name: '搜索赛事' });
    await search.fill('mcm');
    assert.equal(await page.locator('.contest').count(), 1);
    const result = page.locator('.contest').first();
    assert.match(await result.innerText(), /本校截止\s+暂无已核实日期/);
    assert.match(await result.innerText(), /组委会截止\s+2027年1月29日\s+04:00/);
    assert.match(await result.getByRole('link', { name: '指导人员报名入口' }).getAttribute('href'), /^https:\/\/www\.contest\.comap\.com\/.+register\.php$/);
    assert.match(await result.getByRole('link', { name: /组委会截止/ }).getAttribute('href'), /instructions\.html$/);
    await search.fill('南山区');
    assert.equal(await page.locator('.contest').count(), 0);
    await page.getByLabel('报名状态').selectOption('all');
    assert.equal(await page.locator('.contest').count(), 1);
    await search.fill('');
    await page.getByLabel('类别').selectOption('数学建模');
    assert.equal(await page.locator('.contest').count(), 2);
    await page.getByLabel('类别').selectOption('');
    await page.getByLabel('报名状态').selectOption('open');
    const active = await page.locator('.contest').evaluateAll(rows => rows.map(el => el.dataset.contest));
    assert.ok(active.indexOf('3chuang-cross-border-17') >= 0 && active.indexOf('3chuang-cross-border-17') < active.indexOf('comap-mcm-icm-2027'));
  }
  assert.deepEqual(errors, [], filename);
  await page.close();
  console.log(`${filename}: passed`);
}

async function main() {
  fs.mkdirSync(evidence, { recursive: true });
  fs.mkdirSync(build, { recursive: true });
  const browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome', headless: true });
  try {
    if (!process.argv[2]) {
      const old = path.join(build, 'v1.html');
      fs.writeFileSync(old, execFileSync('git', ['show', 'v1:site/index.html'], { cwd: root }));
      for (const [device, viewport] of Object.entries(viewports)) {
        await inspect(browser, pathToFileURL(old).href, viewport, `v1-${device}.png`, false);
      }
    }
    const label = process.argv[2]?.startsWith('https:') ? 'published' : process.argv[2] ? 'live-local' : 'v2';
    for (const [device, viewport] of Object.entries(viewports)) {
      await inspect(browser, address, viewport, `${label}-${device}.png`, true);
    }
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
