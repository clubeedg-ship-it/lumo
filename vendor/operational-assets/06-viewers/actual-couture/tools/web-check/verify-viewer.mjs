import {chromium} from 'playwright';
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';

const url = process.argv[2] || 'https://actual-couture.oopuo.nl/';
const root = path.resolve(import.meta.dirname, '../..');
const out = path.join(root, 'verification/viewer');
await fs.mkdir(out, {recursive: true});
const browser = await chromium.launch({
  executablePath: '/home/otavio/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome',
  headless: true,
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--disable-gpu-sandbox'],
});
const reports = [];
try {
  for (const [name, viewport, isMobile] of [['desktop', {width: 1440, height: 1000}, false], ['mobile', {width: 390, height: 844}, true]]) {
    const context = await browser.newContext({viewport, isMobile, hasTouch: isMobile, deviceScaleFactor: 1});
    const page = await context.newPage();
    const errors = [];
    const failedResponses = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('response', r => {if (r.status() >= 400 && r.url().startsWith(url)) failedResponses.push({url: r.url(), status: r.status()});});
    const response = await page.goto(url, {waitUntil: 'domcontentloaded', timeout: 60000});
    assert.equal(response.status(), 200);
    await page.waitForFunction(() => window.__viewerReady === true, null, {timeout: 90000});
    const state = await page.evaluate(() => {
      const model = document.querySelector('#building');
      return {loaded: model.loaded, dimensions: model.getDimensions(), materials: model.model.materials.length, horizontalOverflow: document.documentElement.scrollWidth > innerWidth, sources: {three: document.querySelector('#source-3dbag').href, building: document.querySelector('#source-bag-building').href, address: document.querySelector('#source-bag-address').href}};
    });
    assert.equal(state.loaded, true);
    assert(state.materials >= 1);
    assert(Math.abs(state.dimensions.x - 16.232) < .01);
    assert(Math.abs(state.dimensions.y - 12.338) < .01);
    assert(Math.abs(state.dimensions.z - 16.418) < .01);
    assert.equal(state.horizontalOverflow, false);
    assert(state.sources.three.endsWith('NL.IMBAG.Pand.0307100000334058'));
    assert(state.sources.building.includes('FILTER='));
    await page.locator('#view-top').click();
    const top = await page.locator('#building').evaluate(el => ({...el.getCameraOrbit()}));
    assert(Math.abs(top.phi) < .001);
    await page.locator('#view-3d').click();
    const perspective = await page.locator('#building').evaluate(el => ({...el.getCameraOrbit()}));
    assert(perspective.phi > .5);
    await page.locator('#rotate').click();
    assert.equal(await page.locator('#building').evaluate(el => el.autoRotate), true);
    await page.locator('#rotate').click();
    assert.equal(await page.locator('#building').evaluate(el => el.autoRotate), false);
    if (!isMobile) {
      const box = await page.locator('#building').boundingBox();
      const before = await page.locator('#building').evaluate(el => el.getCameraOrbit().theta);
      await page.mouse.move(box.x + box.width * .5, box.y + box.height * .45);
      await page.mouse.down();
      await page.mouse.move(box.x + box.width * .65, box.y + box.height * .5, {steps: 12});
      await page.mouse.up();
      await page.waitForFunction(before => Math.abs(document.querySelector('#building').getCameraOrbit().theta - before) > .03, before, {timeout: 10000});
    }
    await page.locator('#reset').click();
    await page.screenshot({path: path.join(out, `${name}-viewer.png`)});
    await page.locator('.source-jump').click();
    const sourcePosition = await page.locator('#sources').evaluate(el => ({top: el.getBoundingClientRect().top, height: innerHeight}));
    assert(sourcePosition.top < sourcePosition.height);
    if (isMobile) await page.screenshot({path: path.join(out, 'mobile-sources.png')});
    assert.equal(errors.length, 0, errors.join('\n'));
    assert.equal(failedResponses.length, 0, JSON.stringify(failedResponses));
    reports.push({name, viewport, http_status: response.status(), state, top_view_camera: top, perspective_camera: perspective, top_reset_rotate_controls: 'PASS', desktop_mouse_orbit: isMobile ? 'not tested as a touch gesture' : 'PASS', page_errors: errors, failed_responses: failedResponses});
    await context.close();
  }
} finally {
  await browser.close();
}
const report = {status: 'PASS', url, tested_at: new Date().toISOString(), reports};
await fs.writeFile(path.join(out, 'browser-verification.json'), JSON.stringify(report, null, 2));
console.log(JSON.stringify(report, null, 2));
