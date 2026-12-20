# docs/ — 輔助文件與可執行範例

主文件是根目錄的 [`網頁製作指南.md`](../網頁製作指南.md)（規格、設計決策、操作、參數對照、FAQ、驗收清單）。
這裡放的是**長範例**與**抽取建議**，避免主文件膨脹後與程式不同步。

| 檔案 | 用途 | 對應主文件 |
|---|---|---|
| [`playwright-check.md`](playwright-check.md) | Playwright 自動化驗證的完整說明（安裝、固定時間、測時段、模擬自動播放被攔截、MCP） | §9.2 |
| [`playwright-check.mjs`](playwright-check.mjs) | 可直接執行的最小驗證腳本（需先 `npm i -D playwright`） | §9.2 |
| [`skill-extraction.md`](skill-extraction.md) | 把本專案轉成 SKILL 的結構、參數清單、執行流程、常見坑 | §10 |

## 同步原則（避免再次不同步）

1. **單一真實來源**：網頁原始碼只在根目錄 [`index.html`](../index.html)；主文件不再內嵌全文，docs 也不複製原始碼。
2. **規格與決策留在主文件**：行為、參數、時段規則、不變量（invariants）只寫在主文件；docs 只放長範例與流程，需要時連回主文件章節。
3. **可執行範例視為程式碼**：`playwright-check.mjs` 改了要能用 `node --check` 驗證；改動 `index.html` 的 DOM id／class／行為時，請同步更新腳本與文件。
4. **連結檢查**：在專案根目錄執行

   ```bash
   python tools/check_docs.py
   ```

   會檢查所有 Markdown 的相對連結與主文件／docs 互相引用的路徑是否存在；`python tools/install_hook.py` 安裝的 pre-push hook 會連同 `check_media.py` 一起執行。
