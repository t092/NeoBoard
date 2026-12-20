# tools/ — 素材最佳化與 push 前檢查

## 檔案

| 檔案 | 用途 |
|---|---|
| `optimize_media.py` | 圖片轉 WebP、影片依指南規格壓縮（就地更新） |

> 影片海報（`pic/*_poster.webp`）目前以 ffmpeg 手動產生：`ffmpeg -y -ss 0.5 -i video/x.mp4 -frames:v 1 -c:v libwebp -quality 80 pic/x_poster.webp`；產生後記得更新 `PLAYLIST[].poster` 的 `?v=`。
| `check_media.py` | 檢查 `pic/`、`video/` 與 `index.html` 參照是否符合規格 |
| `check_docs.py` | 檢查 Markdown 文件的相對連結與行內路徑參照 |
| `githooks/pre-push` | git pre-push hook，push 前自動呼叫 `check_media.py` 與 `check_docs.py` |
| `install_hook.py` | 一行設定 `git config core.hooksPath tools/githooks` |

> 所有指令都在**專案根目錄**執行；腳本會自動以 `tools/` 的上一層作為專案根目錄，找 `pic/`、`video/`、`index.html`。

## 首次安裝 push 前檢查

```bash
python tools/install_hook.py
```

之後執行 `git push` 時會先自動檢查媒體素材；未通過會中止 push 並列出原因與修正指令。

略過檢查：`git push --no-verify`（不建議）。

## 手動使用

```bash
# 只檢查（不改檔案）
python tools/check_media.py

# 忽略通過記號，全部重新檢查
python tools/check_media.py --force

# 只檢查文件連結與參照
python tools/check_docs.py

# 自動轉檔／壓縮（先看預計動作可用 --dry-run）
python tools/optimize_media.py --dry-run
python tools/optimize_media.py

# 壓縮前備份原檔到 pic/_originals、video/_originals
python tools/optimize_media.py --backup

# 圖片轉檔後同步更新 index.html 的 src 參照
python tools/optimize_media.py --update-html
```

## 檢查規則

- **圖片（`pic/`）**：必須 `.webp`、可解碼、尺寸 ≤ 1920×1080、檔案 ≤ 1 MB。非 16:9 僅警告不擋（舞台使用 `object-fit: contain`，會留邊不裁切）。
- **影片（`video/`）**：`.mp4`、H.264 High@4.0、`yuv420p`、解析度 ≤ 1280×720、fps ≤ 30、AAC 48 kHz stereo、`+faststart`、總碼率約 ≤ 1 Mbps、單檔 ≤ 10 MB（長影片依「碼率上限 × 時長」換算容許大小）。無音軌會被擋。
- **`index.html`**：`src: '...'` 與影片 `poster: '...'` 參照的檔案必須存在（`?v=` 查詢字串會被忽略）。
- **文件（`check_docs.py`）**：根目錄與 `docs/` 的 Markdown 相對連結、行內 `docs/…`／`tools/…`／`pic/…`／`video/…` 路徑必須存在；主文件不得再內嵌整份 `index.html` 原始碼。
- 規則有調整時，遞增 `tools/check_media.py` 的 `SPEC_VERSION`，所有記號會自動失效重驗。

## 「通過記號」怎麼運作

- 通過檢查的檔案，以**檔案內容 SHA-256** 記錄在 `.git/media-check-pass.json`。
- 下次 push／檢查時，若檔案內容沒變（雜湊與大小相同）就直接跳過，不重新執行 ffprobe / 圖片解碼。
- 檔案一旦修改、替換，雜湊不同就會重新檢查；檢查失敗的檔案不留下記號。
- 記號檔放在 `.git/` 裡面，**不會被 commit、也不會部署到 GitHub Pages**；也沒有改動任何素材檔名（改檔名會讓 `index.html` 的 `PLAYLIST` 失效）。
- 這是本機快取：同一個 clone 第一次檢查會全部驗過一次，之後只驗新增或改動的檔案。

## 需求

- Python 3.9+（圖片檢查／轉檔需要 Pillow：`pip install Pillow`）
- 影片檢查與壓縮需要 `ffmpeg`、`ffprobe`（PATH 或 `C:/Wintools/FFMPEG`，亦可用 `--ffmpeg-dir` 指定）
