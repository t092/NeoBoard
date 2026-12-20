#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
福科輔導室媒體素材檢查工具（git push 前檢查）
================================================

檢查 `pic/` 與 `video/` 下所有圖片／影片是否符合《網頁製作指南》規格：
  圖片：必須是 WebP、可解碼、尺寸 ≤ 1920x1080、檔案 ≤ 1 MB
  影片：MP4 / H.264 / yuv420p / ≤ 1280x720 / fps ≤ 30 /
        AAC 48 kHz stereo / +faststart / 總碼率與單檔大小符合建議
  另外檢查 index.html 的 PLAYLIST（src 與 poster）是否參照到不存在的檔案

通過檢查的檔案會在 `.git/media-check-pass.json` 留下記號（SHA-256 內容雜湊），
下次檢查時只要檔案內容沒變就會跳過，不重複驗證；檔案一改動就會重新檢查。
記號檔放在 `.git/` 內，不會被 commit 或部署到 GitHub。

用法：
  python tools/check_media.py              # 檢查所有媒體
  python tools/check_media.py --force      # 忽略記號，全部重新檢查
  python tools/check_media.py --pre-push   # 給 git pre-push hook 呼叫（輸出較精簡）
  python tools/check_media.py --ffmpeg-dir C:/Wintools/FFMPEG
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import optimize_media as om  # noqa: E402  同資料夾的素材最佳化工具（共用規格與 probe）

ROOT = om.ROOT
MEDIA_DIRS = ('pic', 'video')
CACHE_FILENAME = 'media-check-pass.json'
# 檢查規則有變動時遞增，讓舊記號全部失效重驗
SPEC_VERSION = 1


# ── 記號檔（通過清單）────────────────────────────────────
def git_dir() -> Path | None:
    try:
        r = subprocess.run(
            ['git', '-C', str(ROOT), 'rev-parse', '--absolute-git-dir'],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
        )
        if r.returncode == 0 and r.stdout.strip():
            return Path(r.stdout.strip())
    except (OSError, FileNotFoundError):
        pass
    d = ROOT / '.git'
    return d if d.is_dir() else None


def load_cache() -> tuple[Path | None, dict]:
    gd = git_dir()
    if gd is None:
        return None, {}
    path = gd / CACHE_FILENAME
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return path, {}
    if not isinstance(data, dict) or data.get('spec_version') != SPEC_VERSION:
        return path, {}
    files = data.get('files')
    return path, files if isinstance(files, dict) else {}


def save_cache(path: Path | None, files: dict) -> None:
    if path is None:
        return
    payload = {
        'spec_version': SPEC_VERSION,
        'files': {k: files[k] for k in sorted(files)},
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        tmp.replace(path)
    except OSError as e:
        print(f'[提示] 無法寫入記號檔 {path}：{e}')


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


# ── 規則檢查 ─────────────────────────────────────────────
def collect_media() -> list[Path]:
    files: list[Path] = []
    for dname in MEDIA_DIRS:
        d = ROOT / dname
        if not d.is_dir():
            continue
        for p in sorted(d.rglob('*')):
            if not p.is_file():
                continue
            rel_parts = p.relative_to(ROOT).parts
            if any(part.startswith('.') or part == '_originals' for part in rel_parts):
                continue
            ext = p.suffix.lower()
            if ext in om.IMAGE_EXTS or ext in om.VIDEO_EXTS:
                files.append(p)
    return files


def check_image(path: Path) -> tuple[list[str], list[str]]:
    issues: list[str] = []
    warns: list[str] = []
    if path.suffix.lower() != '.webp':
        issues.append(f'格式為 {path.suffix or "無副檔名"}，應為 .webp（請執行 python tools/optimize_media.py）')
    size = path.stat().st_size
    if size > om.WEBP_RECOMPRESS_BYTES:
        issues.append(f'檔案 {om.human(size)} 超過上限 {om.human(om.WEBP_RECOMPRESS_BYTES)}')
    if om.Image is None:
        issues.append('缺少 Pillow，無法檢查圖片（pip install Pillow）')
        return issues, warns
    try:
        with om.Image.open(path) as im:
            w, h = im.size
            im.verify()
    except Exception as e:
        issues.append(f'無法解碼：{e}')
        return issues, warns
    if w > om.IMAGE_MAX_W or h > om.IMAGE_MAX_H:
        issues.append(f'解析度 {w}x{h} 超過 {om.IMAGE_MAX_W}x{om.IMAGE_MAX_H}')
    if h and abs(w / h - 16 / 9) > 0.02:
        warns.append(f'比例 {w}x{h} 非 16:9，contain 顯示時會留邊')
    return issues, warns


def check_video(path: Path, ffprobe: Path | None) -> tuple[list[str], list[str]]:
    issues: list[str] = []
    if path.suffix.lower() != '.mp4':
        issues.append(f'格式為 {path.suffix or "無副檔名"}，應為 .mp4（請執行 python tools/optimize_media.py）')
    if ffprobe is None:
        issues.append('找不到 ffprobe，無法檢查影片（請安裝 ffmpeg 或用 --ffmpeg-dir 指定）')
        return issues, []
    try:
        info = om.probe(path, ffprobe)
    except Exception as e:
        issues.append(f'無法讀取影片：{e}')
        return issues, []
    issues += om.video_issues(info, path)
    return issues, []


def check_index_refs() -> list[str]:
    html = ROOT / 'index.html'
    if not html.exists():
        return []
    text = html.read_text(encoding='utf-8')
    refs = re.findall(r"(?:src|poster):\s*['\"]([^'\"]+)['\"]", text)
    problems: list[str] = []
    for r in refs:
        if '://' in r or r.startswith('data:'):
            continue
        rel = r.split('?', 1)[0].split('#', 1)[0]
        if not (ROOT / rel).exists():
            problems.append(f'index.html 參照的檔案不存在：{r}')
    return problems


# ── 主程式 ───────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    ap = argparse.ArgumentParser(description='檢查公告圖片與影片是否符合規格（push 前檢查）')
    ap.add_argument('--pre-push', action='store_true', help='git pre-push hook 模式')
    ap.add_argument('--force', action='store_true', help='忽略通過記號，全部重新檢查')
    ap.add_argument('--ffmpeg-dir', help='ffmpeg 與 ffprobe 所在資料夾')
    args = ap.parse_args(argv)

    media = collect_media()
    cache_path, cache = load_cache()
    new_cache: dict = {}

    ffprobe = None
    if any(p.suffix.lower() in om.VIDEO_EXTS for p in media):
        ffprobe = om.find_tool('ffprobe', args.ffmpeg_dir)

    def cache_label() -> str:
        if cache_path is None:
            return '（無 git 目錄，不使用記號）'
        try:
            return cache_path.relative_to(ROOT).as_posix()
        except ValueError:
            return str(cache_path)

    failures: list[tuple[str, list[str]]] = []
    checked = 0
    skipped = 0

    for p in media:
        rel = p.relative_to(ROOT).as_posix()
        try:
            digest = sha256_file(p)
        except OSError as e:
            failures.append((rel, [f'無法讀取檔案：{e}']))
            continue

        entry = cache.get(rel)
        if (not args.force and isinstance(entry, dict)
                and entry.get('sha256') == digest
                and entry.get('size') == p.stat().st_size):
            new_cache[rel] = entry
            skipped += 1
            if not args.pre_push:
                print(f'[記號跳過] {rel}（內容未變，先前已通過）')
            continue

        checked += 1
        ext = p.suffix.lower()
        if ext in om.IMAGE_EXTS:
            issues, warns = check_image(p)
        else:
            issues, warns = check_video(p, ffprobe)

        if issues:
            failures.append((rel, issues))
            print(f'[FAIL] {rel}')
            for issue in issues:
                print(f'       - {issue}')
        else:
            new_cache[rel] = {'sha256': digest, 'size': p.stat().st_size}
            if not args.pre_push or warns:
                print(f'[PASS] {rel}')
            for w in warns:
                print(f'       注意：{w}')

    # 檢查 index.html 的參照
    ref_problems = check_index_refs()
    for msg in ref_problems:
        print(f'[FAIL] {msg}')

    # 寫回記號檔（只保留目前存在且通過的檔案）
    if cache_path is not None:
        save_cache(cache_path, new_cache)

    total = len(media)
    if failures or ref_problems:
        print('── 媒體檢查未通過 ──')
        print(f'失敗 {len(failures)} 個媒體、{len(ref_problems)} 個 index 參照問題；'
              f'新檢查 {checked}、記號跳過 {skipped}')
        print('請執行：python tools/optimize_media.py')
        print('修正後重新 commit，再 git push。')
        if cache_path is not None and new_cache:
            print(f'已通過的檔案已寫入記號：{cache_label()}')
        return 1

    if skipped == total and total:
        print(f'[媒體檢查] 通過：{total} 個媒體全部沿用通過記號（{cache_label()}）')
    else:
        print(f'[媒體檢查] 通過：新檢查 {checked} 個、記號跳過 {skipped} 個'
              f'（記號：{cache_label()}）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
