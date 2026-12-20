#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
福科輔導室素材最佳化小工具
==========================

掃描目錄中的圖片與影片：
  圖片：轉成 WebP（quality 85，必要時縮到 1920x1080 以內），預設刪除原檔
  影片：依《網頁製作指南》規格壓縮（H.264 High@4.0 / yuv420p / 最長邊 1280x720 /
        CRF 25 + maxrate 800k / AAC 128k 48kHz stereo / +faststart）
        已符合規格的影片會跳過，不重複編碼造成二次損失；無音軌會補上靜音軌

用法（在專案根目錄執行）：
  python tools/optimize_media.py                # 處理 ./pic 與 ./video
  python tools/optimize_media.py --dry-run      # 只檢查、列出問題，不修改檔案
  python tools/optimize_media.py --force        # 即使已符合規格也重新轉檔
  python tools/optimize_media.py --backup       # 覆寫前備份到 <目錄>/_originals/
  python tools/optimize_media.py --update-html  # 圖片轉檔後同步更新 index.html 參照
  python tools/optimize_media.py pic video      # 指定要處理的檔案或目錄
  python tools/optimize_media.py --ffmpeg-dir C:/Wintools/FFMPEG

push 前自動檢查請見 tools/check_media.py 與 tools/githooks/pre-push。

需求：Python 3.9+、Pillow（import PIL）、ffmpeg、ffprobe（處理影片時才需要）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

try:
    from PIL import Image, ImageOps
except ImportError:  # 讓 --help 在缺少 Pillow 時仍可用
    Image = None
    ImageOps = None

# ── 規格常數（與《網頁製作指南》§2.3 一致）─────────────────
IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.gif', '.webp'}
VIDEO_EXTS = {'.mp4', '.mov', '.mkv', '.avi', '.webm', '.m4v', '.wmv', '.flv'}

WEBP_QUALITY = 85
WEBP_METHOD = 6
IMAGE_MAX_W, IMAGE_MAX_H = 1920, 1080
# 已存在的 WebP 超過此大小（指南上限 1 MB）時才重新壓縮；尺寸合格就跳過，避免重複壓縮造成世代損失
WEBP_RECOMPRESS_BYTES = 1024 * 1024

VIDEO_MAX_W, VIDEO_MAX_H = 1280, 720
VIDEO_MAX_FPS = 30.5
VIDEO_CRF = 25
VIDEO_MAXRATE = '800k'
VIDEO_BUFSIZE = '1600k'
VIDEO_TOTAL_BITRATE_MAX = 1_000_000   # 指南建議總碼率上限
VIDEO_STREAM_BITRATE_MAX = 900_000    # 影片流碼率建議上限
# 短片（數秒）或容器開銷可能讓實際平均碼率略高於 maxrate；保留容忍值避免重複轉碼
VIDEO_TOTAL_BITRATE_TOLERANCE = 1.25
VIDEO_STREAM_BITRATE_TOLERANCE = 1.20
VIDEO_MAX_BYTES = 10 * 1024 * 1024

ROOT = Path(__file__).resolve().parent.parent   # 專案根目錄（tools/ 的上一層）


def human(n: float) -> str:
    n = int(max(0, n))
    if n >= 1024 * 1024:
        return f'{n / 1024 / 1024:.2f} MB'
    if n >= 1024:
        return f'{n / 1024:.0f} KB'
    return f'{n} B'


def rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def backup_file(path: Path, backup_root: Path | None) -> None:
    if backup_root is None:
        return
    backup_root.mkdir(parents=True, exist_ok=True)
    dest = backup_root / path.name
    i = 1
    while dest.exists():
        dest = backup_root / f'{path.stem}.{i}{path.suffix}'
        i += 1
    shutil.copy2(path, dest)


# ── 圖片 ─────────────────────────────────────────────────
def process_image(path: Path, force: bool, dry_run: bool,
                  backup_root: Path | None) -> dict:
    result = {'kind': 'image', 'path': path, 'action': 'skip', 'old_size': 0, 'new_size': 0, 'note': ''}
    ext = path.suffix.lower()
    old_size = path.stat().st_size
    result['old_size'] = old_size

    if ext == '.webp' and not force:
        try:
            with Image.open(path) as im:
                w, h = im.size
        except Exception as e:
            result['note'] = f'無法讀取 WebP：{e}'
            return result
        if old_size <= WEBP_RECOMPRESS_BYTES and w <= IMAGE_MAX_W and h <= IMAGE_MAX_H:
            result['note'] = f'已符合規格（{w}x{h}，{human(old_size)}）'
            return result

    target = path.with_suffix('.webp')
    if dry_run:
        result.update(action='convert', note=f'將轉為 WebP（{human(old_size)} → 預估約 180–250 KB）')
        return result

    if Image is None:
        raise RuntimeError('缺少 Pillow，請先執行：pip install Pillow')
    try:
        with Image.open(path) as im:
            is_gif = (ext == '.gif')
            im = ImageOps.exif_transpose(im)
            w, h = im.size
            has_alpha = im.mode in ('RGBA', 'LA') or (im.mode == 'P' and 'transparency' in im.info)
            if has_alpha:
                rgba = im.convert('RGBA')
                # 透明區域用舞台底色（--paper-2）填滿
                bg = Image.new('RGB', rgba.size, (243, 239, 232))
                bg.paste(rgba, mask=rgba.split()[-1])
                rgb = bg
            else:
                rgb = im.convert('RGB')

            scale = min(1.0, IMAGE_MAX_W / w, IMAGE_MAX_H / h)
            note_parts = []
            if scale < 1.0:
                nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
                resample = getattr(Image, 'Resampling', Image).LANCZOS
                rgb = rgb.resize((nw, nh), resample)
                note_parts.append(f'縮放 {w}x{h} → {nw}x{nh}')
            ratio = w / h if h else 0
            if abs(ratio - 16 / 9) > 0.02:
                note_parts.append(f'注意：比例 {w}x{h} 非 16:9，contain 顯示時會留邊')
            if is_gif:
                note_parts.append('GIF 僅取第一幀')
    except Exception as e:
        result['note'] = f'讀取失敗：{e}'
        return result

    if backup_root is not None:
        backup_file(path, backup_root)

    tmp = target.with_name(f'.{target.stem}.tmp{os.getpid()}.webp')
    try:
        rgb.save(tmp, 'WEBP', quality=WEBP_QUALITY, method=WEBP_METHOD)
        # 簡單驗證輸出可解碼
        with Image.open(tmp) as check:
            check.verify()
        os.replace(tmp, target)
        if path.resolve() != target.resolve():
            path.unlink()
    finally:
        if tmp.exists():
            tmp.unlink()

    new_size = target.stat().st_size
    result.update(action='convert', new_size=new_size)
    dst = rel(target) if path.resolve() != target.resolve() else rel(path)
    result['note'] = '；'.join(note_parts)
    result['dst'] = dst
    return result


# ── 影片 ─────────────────────────────────────────────────
def find_tool(name: str, ffmpeg_dir: str | None = None) -> Path | None:
    candidates: list[Path] = []
    if ffmpeg_dir:
        d = Path(ffmpeg_dir)
        candidates += [d / (name + '.exe'), d / name]
    which = shutil.which(name)
    if which:
        candidates.append(Path(which))
    candidates += [
        Path('C:/Wintools/FFMPEG') / (name + '.exe'),
        Path('/usr/bin') / name,
        Path('/usr/local/bin') / name,
        Path('/opt/homebrew/bin') / name,
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')


def probe(path: Path, ffprobe: Path) -> dict:
    r = run([str(ffprobe), '-v', 'error', '-print_format', 'json',
             '-show_format', '-show_streams', str(path)])
    if r.returncode != 0:
        raise RuntimeError((r.stderr or 'ffprobe 失敗').strip())
    return json.loads(r.stdout)


def parse_fps(s: str | None) -> float:
    if not s:
        return 0.0
    try:
        if '/' in s:
            a, b = s.split('/', 1)
            return float(a) / float(b) if float(b) else 0.0
        return float(s)
    except (ValueError, ZeroDivisionError):
        return 0.0


def has_faststart(path: Path) -> bool:
    with open(path, 'rb') as f:
        head = f.read(min(path.stat().st_size, 4 * 1024 * 1024))
    moov = head.find(b'moov')
    mdat = head.find(b'mdat')
    return moov != -1 and (mdat == -1 or moov < mdat)


def video_streams(info: dict) -> tuple[dict | None, dict | None]:
    streams = info.get('streams', [])
    v = next((s for s in streams if s.get('codec_type') == 'video'), None)
    a = next((s for s in streams if s.get('codec_type') == 'audio'), None)
    return v, a


def video_issues(info: dict, path: Path) -> list[str]:
    """回傳不符合指南規格的原因清單（空清單＝符合）。"""
    issues: list[str] = []
    fmt = info.get('format', {})
    v, a = video_streams(info)

    if not v:
        issues.append('無影像串流')
    else:
        if v.get('codec_name') != 'h264':
            issues.append(f"影片編碼 {v.get('codec_name')}（應為 h264）")
        if v.get('pix_fmt') != 'yuv420p':
            issues.append(f"像素格式 {v.get('pix_fmt')}（應為 yuv420p）")
        w, h = int(v.get('width') or 0), int(v.get('height') or 0)
        if w > VIDEO_MAX_W or h > VIDEO_MAX_H:
            issues.append(f'解析度 {w}x{h} 超過 {VIDEO_MAX_W}x{VIDEO_MAX_H}')
        fps = parse_fps(v.get('avg_frame_rate') or v.get('r_frame_rate'))
        if fps > VIDEO_MAX_FPS:
            issues.append(f'fps {fps:.1f} 超過 30')
        vbr = int(v.get('bit_rate') or 0)
        if vbr and vbr > VIDEO_STREAM_BITRATE_MAX * VIDEO_STREAM_BITRATE_TOLERANCE:
            issues.append(f'影片碼率 {vbr // 1000} kbps 超過建議上限 900 kbps')
        if v.get('profile') and str(v.get('profile')).lower() not in ('high', 'constrained baseline', 'baseline', 'main'):
            issues.append(f"profile {v.get('profile')} 非 High")

    if not a:
        issues.append('無音軌（將補上靜音軌）')
    else:
        if a.get('codec_name') != 'aac':
            issues.append(f"音訊編碼 {a.get('codec_name')}（應為 aac）")
        if int(a.get('sample_rate') or 0) != 48000:
            issues.append(f"音訊取樣率 {a.get('sample_rate')}（應為 48000）")
        if int(a.get('channels') or 0) != 2:
            issues.append(f"音訊聲道 {a.get('channels')}（應為 2）")

    total_br = int(fmt.get('bit_rate') or 0)
    if total_br > VIDEO_TOTAL_BITRATE_MAX * VIDEO_TOTAL_BITRATE_TOLERANCE:
        issues.append(f'總碼率 {total_br // 1000} kbps 超過建議上限 1000 kbps')
    size = int(fmt.get('size') or path.stat().st_size)
    # 長影片以「總碼率上限 × 容忍值 × 時長 / 8」換算容許大小（再加 5% 容器開銷），
    # 否則 2–3 分鐘影片在 ≤1 Mbps 下不可能同時 ≤10 MB，會每次都被判定需重轉。
    size_limit = VIDEO_MAX_BYTES
    try:
        duration = float(fmt.get('duration') or 0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration > 0:
        size_limit = max(
            VIDEO_MAX_BYTES,
            int(duration * VIDEO_TOTAL_BITRATE_MAX * VIDEO_TOTAL_BITRATE_TOLERANCE / 8 * 1.05),
        )
    if size > size_limit:
        issues.append(f'檔案 {human(size)} 超過上限 {human(size_limit)}（依時長與碼率換算）')
    if not has_faststart(path):
        issues.append('moov 不在檔案開頭（未做 faststart）')
    return issues


def verify_video_output(info: dict, path: Path) -> list[str]:
    """輸出檔的硬性檢查（碼率允許因容器而略有波動，不在此檢查）。"""
    problems: list[str] = []
    v, a = video_streams(info)
    if not v:
        return ['輸出無影像串流']
    if v.get('codec_name') != 'h264':
        problems.append(f"codec={v.get('codec_name')}")
    if v.get('pix_fmt') != 'yuv420p':
        problems.append(f"pix_fmt={v.get('pix_fmt')}")
    if int(v.get('width') or 0) > VIDEO_MAX_W or int(v.get('height') or 0) > VIDEO_MAX_H:
        problems.append('解析度超標')
    if parse_fps(v.get('avg_frame_rate') or v.get('r_frame_rate')) > VIDEO_MAX_FPS:
        problems.append('fps 超標')
    if not a or a.get('codec_name') != 'aac':
        problems.append('缺少 AAC 音軌')
    elif int(a.get('sample_rate') or 0) != 48000 or int(a.get('channels') or 0) != 2:
        problems.append('音訊非 48kHz stereo')
    if not has_faststart(path):
        problems.append('未做 faststart')
    return problems


def process_video(path: Path, force: bool, dry_run: bool, backup_root: Path | None,
                  ffmpeg: Path, ffprobe: Path) -> dict:
    result = {'kind': 'video', 'path': path, 'action': 'skip', 'old_size': 0, 'new_size': 0, 'note': ''}
    old_size = path.stat().st_size
    result['old_size'] = old_size

    try:
        info = probe(path, ffprobe)
    except Exception as e:
        result['note'] = f'無法讀取影片資訊：{e}'
        return result

    issues = [] if force else video_issues(info, path)
    if not issues:
        result['note'] = f'已符合規格（{human(old_size)}）'
        return result

    target = path.with_suffix('.mp4')
    if dry_run:
        why = '；'.join(issues) if issues else '--force 強制重新編碼'
        result.update(action='transcode', new_size=old_size, note=f'需重新編碼：{why}')
        return result

    v, _ = video_streams(info)
    w = int((v or {}).get('width') or 0)
    h = int((v or {}).get('height') or 0)
    has_audio = any(s.get('codec_type') == 'audio' for s in info.get('streams', []))

    vf_parts: list[str] = []
    if w and h and (w > VIDEO_MAX_W or h > VIDEO_MAX_H):
        scale = min(VIDEO_MAX_W / w, VIDEO_MAX_H / h)
        nw = max(2, int(round(w * scale / 2)) * 2)
        nh = max(2, int(round(h * scale / 2)) * 2)
        vf_parts.append(f'scale={nw}:{nh}:flags=lanczos')
    fps = parse_fps((v or {}).get('avg_frame_rate') or (v or {}).get('r_frame_rate'))
    if fps > VIDEO_MAX_FPS:
        vf_parts.append('fps=30')

    tmp = target.with_name(f'.{target.stem}.tmp{os.getpid()}.mp4')
    cmd: list[str] = [str(ffmpeg), '-y', '-hide_banner', '-loglevel', 'error', '-i', str(path)]
    if not has_audio:
        cmd += ['-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
    cmd += ['-map', '0:v:0']
    if has_audio:
        cmd += ['-map', '0:a:0']
    else:
        cmd += ['-map', '1:a:0', '-shortest']
    if vf_parts:
        cmd += ['-vf', ','.join(vf_parts)]
    cmd += [
        '-c:v', 'libx264', '-preset', 'slow', '-crf', str(VIDEO_CRF),
        '-maxrate', VIDEO_MAXRATE, '-bufsize', VIDEO_BUFSIZE,
        '-pix_fmt', 'yuv420p', '-profile:v', 'high', '-level', '4.0',
        '-c:a', 'aac', '-b:a', '128k', '-ar', '48000', '-ac', '2',
        '-movflags', '+faststart',
        str(tmp),
    ]

    try:
        r = run(cmd)
        if r.returncode != 0:
            raise RuntimeError((r.stderr or 'ffmpeg 失敗').strip())
        out_info = probe(tmp, ffprobe)
        problems = verify_video_output(out_info, tmp)
        if problems:
            raise RuntimeError('輸出驗證失敗：' + '、'.join(problems))

        if backup_root is not None:
            backup_file(path, backup_root)

        os.replace(tmp, target)
        if path.resolve() != target.resolve():
            path.unlink()
    finally:
        if tmp.exists():
            tmp.unlink()

    new_size = target.stat().st_size
    result.update(action='transcode', new_size=new_size)
    result['note'] = '重新編碼完成'
    result['dst'] = rel(target) if path.resolve() != target.resolve() else rel(path)
    return result


# ── index.html 參照同步／檢查 ────────────────────────────
def update_html_refs(mapping: dict[str, str]) -> int:
    html = ROOT / 'index.html'
    if not mapping or not html.exists():
        return 0
    text = html.read_text(encoding='utf-8')
    count = 0
    for old, new in mapping.items():
        n = text.count(old)
        if n:
            text = text.replace(old, new)
            count += n
    if count:
        tmp = html.with_name(f'.index.tmp{os.getpid()}.html')
        tmp.write_text(text, encoding='utf-8')
        os.replace(tmp, html)
    return count


def warn_missing_html_refs() -> None:
    html = ROOT / 'index.html'
    if not html.exists():
        return
    text = html.read_text(encoding='utf-8')
    refs = re.findall(r"(?:src|poster):\s*'([^']+)'", text)
    missing = [r for r in refs
               if not (ROOT / r.split('?', 1)[0].split('#', 1)[0]).exists()]
    for m in missing:
        print(f'[警告] index.html 參照的檔案不存在：{m}（若剛轉檔，請加 --update-html 或手動更新）')


# ── 主程式 ───────────────────────────────────────────────
def collect_files(paths: list[Path]) -> tuple[list[Path], list[Path]]:
    images: list[Path] = []
    videos: list[Path] = []
    for p in paths:
        if p.is_file():
            ext = p.suffix.lower()
            if ext in IMAGE_EXTS:
                images.append(p)
            elif ext in VIDEO_EXTS:
                videos.append(p)
            else:
                print(f'[略過] 不支援的檔案類型：{p}')
        elif p.is_dir():
            for f in sorted(p.iterdir()):
                if not f.is_file() or f.name.startswith('.'):
                    continue
                ext = f.suffix.lower()
                if ext in IMAGE_EXTS:
                    images.append(f)
                elif ext in VIDEO_EXTS:
                    videos.append(f)
        else:
            print(f'[略過] 找不到：{p}')
    return images, videos


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    ap = argparse.ArgumentParser(description='壓縮/轉換目錄中的公告圖片與影片')
    ap.add_argument('paths', nargs='*', help='要處理的檔案或目錄（預設：pic/ 與 video/）')
    ap.add_argument('--dry-run', action='store_true', help='只檢查並列出問題，不修改任何檔案')
    ap.add_argument('--force', action='store_true', help='即使已符合規格也重新轉檔/壓縮')
    ap.add_argument('--backup', action='store_true', help='覆寫前把原檔備份到 <目錄>/_originals/')
    ap.add_argument('--update-html', action='store_true', help='圖片檔名改變時同步更新 index.html 的 src 參照')
    ap.add_argument('--ffmpeg-dir', help='ffmpeg 與 ffprobe 所在資料夾')
    args = ap.parse_args(argv)

    targets = [Path(p) for p in args.paths] if args.paths else [ROOT / 'pic', ROOT / 'video']
    images, videos = collect_files(targets)

    if not images and not videos:
        print('找不到可處理的圖片或影片。')
        return 0

    stats = {'img_conv': 0, 'img_skip': 0, 'vid_conv': 0, 'vid_skip': 0,
             'old': 0, 'new': 0, 'html_refs': 0}
    html_map: dict[str, str] = {}

    if images:
        print(f'── 圖片（{len(images)} 個）──')
        for p in images:
            backup_root = (p.parent / '_originals') if args.backup else None
            try:
                r = process_image(p, args.force, args.dry_run, backup_root)
            except Exception as e:
                print(f'[失敗] {rel(p)}：{e}')
                continue
            if r['action'] == 'convert':
                stats['img_conv'] += 1
                stats['old'] += r['old_size']
                stats['new'] += r['new_size'] if not args.dry_run else 0
                if args.dry_run:
                    print(f"[預計] {rel(p)} → {rel(p.with_suffix('.webp'))}（{human(r['old_size'])} → 預估 180–250 KB）")
                else:
                    saved = r['old_size'] - r['new_size']
                    pct = (saved / r['old_size'] * 100) if r['old_size'] else 0
                    extra = f"（{r['note']}）" if r['note'] else ''
                    print(f"[轉檔] {rel(p)} → {r.get('dst', rel(p.with_suffix('.webp')))}"
                          f"（{human(r['old_size'])} → {human(r['new_size'])}，省 {pct:.0f}%）{extra}")
                    if p.resolve() != p.with_suffix('.webp').resolve():
                        old_src = rel(p)
                        new_src = rel(p.with_suffix('.webp'))
                        html_map[old_src] = new_src
            else:
                stats['img_skip'] += 1
                extra = f"：{r['note']}" if r['note'] else ''
                print(f'[跳過] {rel(p)}{extra}')

    if videos:
        print(f'── 影片（{len(videos)} 個）──')
        ffmpeg = find_tool('ffmpeg', args.ffmpeg_dir)
        ffprobe = find_tool('ffprobe', args.ffmpeg_dir)
        if not ffmpeg or not ffprobe:
            print('[錯誤] 找不到 ffmpeg 或 ffprobe；請安裝或使用 --ffmpeg-dir 指定資料夾。')
            return 1
        for p in videos:
            backup_root = (p.parent / '_originals') if args.backup else None
            try:
                r = process_video(p, args.force, args.dry_run, backup_root, ffmpeg, ffprobe)
            except Exception as e:
                print(f'[失敗] {rel(p)}：{e}')
                stats['vid_skip'] += 1
                continue
            if r['action'] == 'transcode':
                stats['vid_conv'] += 1
                stats['old'] += r['old_size']
                if args.dry_run:
                    print(f"[預計] {rel(p)}：{r['note']}")
                else:
                    stats['new'] += r['new_size']
                    saved = r['old_size'] - r['new_size']
                    pct = (saved / r['old_size'] * 100) if r['old_size'] else 0
                    print(f"[完成] {rel(p)}（{human(r['old_size'])} → {human(r['new_size'])}，"
                          f"省 {pct:.0f}%）")
            else:
                stats['vid_skip'] += 1
                extra = f"：{r['note']}" if r['note'] else ''
                print(f'[跳過] {rel(p)}{extra}')

    if args.update_html and html_map and not args.dry_run:
        stats['html_refs'] = update_html_refs(html_map)
        if stats['html_refs']:
            print(f"[HTML] index.html 已更新 {stats['html_refs']} 處參照")

    print('── 摘要 ──')
    if args.dry_run:
        print(f"預計轉檔：圖片 {stats['img_conv']}、影片 {stats['vid_conv']}；"
              f"跳過：圖片 {stats['img_skip']}、影片 {stats['vid_skip']}（--dry-run 未修改檔案）")
    else:
        saved = stats['old'] - stats['new']
        pct = (saved / stats['old'] * 100) if stats['old'] else 0
        print(f"轉檔完成：圖片 {stats['img_conv']}、影片 {stats['vid_conv']}；"
              f"跳過：圖片 {stats['img_skip']}、影片 {stats['vid_skip']}")
        print(f'體積：{human(stats["old"])} → {human(stats["new"])}（省 {human(saved)}，{pct:.0f}%）')
    if args.backup and not args.dry_run:
        print('原檔備份於各目錄的 _originals/ 子資料夾。')
    if not args.update_html:
        warn_missing_html_refs()
    return 0


if __name__ == '__main__':
    sys.exit(main())
