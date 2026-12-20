# Playwright 自動化驗證（可選）

> 主文件：[`../網頁製作指南.md`](../網頁製作指南.md)（§9 驗證與測試）
> 可執行腳本：[`playwright-check.mjs`](playwright-check.mjs)
> **給不熟 Playwright 的維護者**：不需要做這一節也能維護與部署網站；主文件 §9.1 的手動驗收清單已足夠。這一節是給想把檢查自動化的開發者，或讓 AI 代理產生 SKILL 時知道可以用哪些方式驗證。

## 安裝（需要 Node.js）

```bash
npm init -y
npm i -D playwright
npx playwright install chromium
```

## 啟動待測頁面

在專案資料夾執行，另開終端機：

```bash
python -m http.server 8765
```

## 最小驗證腳本

內容同 [`playwright-check.mjs`](playwright-check.mjs)（複製到專案根目錄執行即可，`BASE` 預設 `http://localhost:8765/index.html`）：

```js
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
```

執行：

```bash
node playwright-check.mjs
```

## 固定時間（freezeNow）怎麼運作

腳本在 `page.goto` 前呼叫 `page.addInitScript()`，用 `FakeDate` 覆寫 `window.Date`，把「現在」固定在 `2026-01-05T08:15:00`（週一 08:15，落在 `08:10-08:20` 的播音時段內、且非週末）。這樣聲音按鈕、`scheduleMuted` 相關斷言不受實際執行時間影響。

- 換測試日：改 `freezeNow('...')` 的 ISO 時間即可（例如週六測 `muteDays`）。
- `addInitScript` 只影響之後的載入，必須在 `page.goto()` 之前呼叫。

## 特殊日期額外靜音（2026-12-23 / 2026-12-24）

腳本第 4 段以 `freezeNow(p, iso)` 開新頁並固定在指定時間，驗證 `#volume.disabled === scheduleMuted`：

| 時間（本地） | 預期 | 原因 |
|---|---|---|
| `2026-12-23T09:10` | 靜音 | 考試日只有中午可出聲，上午原播音時段被收緊 |
| `2026-12-23T12:20` | 可播 | `12:15-12:30` 落在「中午 `12:00-13:00`」與原時間表的交集內 |
| `2026-12-23T14:50` | 靜音 | 非中午 |
| `2026-12-24T10:00` | 靜音 | `00:00-11:45` 額外靜音 |
| `2026-12-24T11:52` | 可播 | 11:45 後依原時間表，`11:50-11:55` 可出聲 |
| `2026-12-24T12:20` | 可播 | 原中午時段 |
| `2026-12-25T09:10` | 可播 | 一般日，特殊日期不生效 |

> `SPECIAL_DATES` 為指定年份（2026）；2027 年起同日不再生效。`NIGHT_DIM` 夜間調暗不受特殊日期影響。

## 測播音時段的其他方法（不需改原始檔）

除了 `freezeNow`，也可以用字串取代：複製一份 `index.html` 成暫存檔，把 `AUDIO_SCHEDULE` 的 `playRanges`／`muteRanges` 改成「包含現在時間」或「排除現在時間」的區間，開啟暫存檔測試，測完刪除。驗證重點：

| 測試設定 | 預期 |
|---|---|
| `muteRanges: ['(現在-1小時)-(現在+1小時)']` | 影片 `muted === true`；`#sound` disabled、文字「🔇 靜音時段」；`#volume` disabled |
| `playRanges: ['(現在+2小時)-(現在+3小時)']` | 同上（時段外自動靜音）|
| `playRanges` 包含現在、`muteRanges` 也包含現在 | 仍是靜音（`muteRanges` 優先）|
| 兩者皆空 | 回到一般手動控制，按鈕可用 |

## 模擬「有聲自動播放被攔截」

在頁面中用 `page.evaluate` 暫時覆寫 `HTMLMediaElement.prototype.play`：未靜音時回傳 rejected Promise、靜音時放行，再點到影片。預期結果：`muted === true`、按鈕文字「🔇 開啟聲音」、影片仍在播放；還原後點按鈕即可解鎖有聲（見主文件 §4.3）。

## Playwright MCP（AI 代理用，可選）

若環境提供 Playwright MCP 工具（`browser_navigate`、`browser_evaluate` 等），可用 `browser_evaluate` 執行上面相同的 `evaluate` 片段做互動檢查；一般維護者不需要接觸這一層。
