// 福科輔導室公告輪播 — Playwright 最小驗證腳本
// 用法：另開終端機 `python -m http.server 8765`，再執行 `node playwright-check.mjs`
// 需先 `npm i -D playwright` 與 `npx playwright install chromium`
// 說明文件：docs/playwright-check.md

import { chromium } from 'playwright';
import assert from 'node:assert/strict';

const BASE = 'http://localhost:8765/index.html';
const browser = await chromium.launch();
const page = await browser.newPage();
const errors = [];
page.on('pageerror', e => errors.push(e.message));
await page.goto(BASE);

// 0. 固定時間到「週一 08:15」（播音時段內、非週末），讓時段相關測試可重現
//    需在 page.goto 之前呼叫（page.addInitScript 只影響之後的載入）
async function freezeNow(targetPage, iso) {
  await targetPage.addInitScript((t) => {
    const Real = Date;
    class FakeDate extends Real {
      constructor(...a) { if (a.length) { super(...a); } else { super(t); } }
      static now() { return new Real(t).getTime(); }
    }
    window.Date = FakeDate;
  }, iso);
}
await freezeNow(page, '2026-01-05T08:15:00'); // 週一 08:15：在 08:10-08:20 播音時段內

// 1. 指示點數量 = 清單長度（目前 13 則）
const dots = page.locator('#dots button');
assert.equal(await dots.count(), 13);

// 2. 逐則切換，確認媒體存在且影片可播放
for (let i = 0; i < 13; i++) {
  await dots.nth(i).click();
  await page.waitForTimeout(1200);
  const active = page.locator('#stage .slide.is-active');
  await active.waitFor();
  if (await active.evaluate(el => el.tagName === 'VIDEO')) {
    const state = await active.evaluate(el => ({
      readyState: el.readyState,
      error: el.error ? el.error.code : null,
      paused: el.paused,
      w: el.videoWidth,
      h: el.videoHeight
    }));
    assert.equal(state.error, null, `第 ${i + 1} 則影片解碼錯誤`);
    assert.ok(state.readyState >= 2, `第 ${i + 1} 則影片尚未載入`);
    assert.equal(state.paused, false, `第 ${i + 1} 則影片未播放`);
  }
}

// 3. 音量滑桿與靜音切換（先點到影片那一則）
await dots.nth(1).click();
await page.waitForTimeout(500);
const video = page.locator('#stage .slide.is-active');

// 拖音量滑桿到 0.3（range input 用 evaluate 觸發 input）
await page.evaluate(() => {
  const el = document.getElementById('volume');
  el.value = '0.3';
  el.dispatchEvent(new Event('input', { bubbles: true }));
});
assert.equal(await video.evaluate(el => el.volume), 0.3);

// 點開聲／關聲按鈕（freezeNow 已固定在播音時段內，按鈕應可用）
const btn = page.locator('#sound');
await btn.waitFor({ state: 'visible' });
assert.equal(await btn.isEnabled(), true, '播音時段內聲音按鈕應可用');
const before = await video.evaluate(el => el.muted);
await btn.click();
assert.equal(await video.evaluate(el => el.muted), !before);
await btn.click();
assert.equal(await video.evaluate(el => el.muted), before);

// 暫停／播放
await page.locator('#pause').click();
assert.equal(await video.evaluate(el => el.paused), true, '暫停後影片應暫停');
assert.equal(await page.locator('#pause').textContent(), '▶ 播放');
await page.locator('#pause').click();
assert.equal(await video.evaluate(el => el.paused), false, '續播後影片應繼續');

// 鍵盤左右鍵切換
await page.locator('body').press('ArrowRight');
assert.match(await page.locator('#cur-idx').textContent(), /^(0[1-9]|1[0-3])$/);

assert.deepEqual(errors, []);

// 4. 特殊日期額外靜音（2026-12-23 / 2026-12-24）：
//    點第 2 則（影片）後，volume 滑桿的 disabled 即等於 scheduleMuted
async function scheduleMutedAt(iso) {
  const p = await browser.newPage();
  await freezeNow(p, iso);
  await p.goto(BASE);
  await p.locator('#dots button').nth(1).click();
  return await p.locator('#volume').evaluate(el => el.disabled);
}
const specialCases = [
  ['2026-12-23T09:10:00', true,  '12/23 上午原播音時段 → 靜音'],
  ['2026-12-23T12:20:00', false, '12/23 中午 12:15-12:30 → 可播'],
  ['2026-12-23T14:50:00', true,  '12/23 下午原播音時段 → 靜音'],
  ['2026-12-24T10:00:00', true,  '12/24 11:45 前 → 靜音'],
  ['2026-12-24T11:52:00', false, '12/24 11:50-11:55 → 可播'],
  ['2026-12-24T12:20:00', false, '12/24 12:15-12:30 → 可播'],
  ['2026-12-25T09:10:00', false, '12/25 一般日 → 可播']
];
for (const [iso, expected, label] of specialCases) {
  assert.equal(await scheduleMutedAt(iso), expected, label);
}
await browser.close();
console.log('ALL OK');
