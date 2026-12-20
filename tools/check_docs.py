#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文件連結與參照檢查（git push 前檢查）

檢查根目錄與 docs/ 的 Markdown：
  1. 相對連結 `[文字](target)` 的目標檔案存在（忽略 http/mailto/頁內錨點）。
  2. 行內程式碼提到的 `docs/…`、`tools/…`、`pic/…`、`video/…` 路徑存在。
  3. 主文件不得再內嵌整份 HTML 原始碼（避免與 index.html 不同步的回歸）。

用法：
  python tools/check_docs.py
  python tools/check_docs.py --pre-push   # 給 git pre-push hook 呼叫（輸出較精簡）
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC_DIRS = (ROOT, ROOT / 'docs')
MAIN_DOC = ROOT / '網頁製作指南.md'

LINK_RE = re.compile(r'\[[^\]]*\]\(([^)]+)\)')
CODE_PATH_RE = re.compile(r'`((?:docs|tools|pic|video)/[A-Za-z0-9_\-./\u4e00-\u9fff]+)`')
SKIP_SCHEMES = ('http://', 'https://', 'mailto:', 'tel:', 'data:', '#')


def iter_markdown() -> list[Path]:
    files: list[Path] = []
    for d in DOC_DIRS:
        if d.is_dir():
            files += sorted(p for p in d.glob('*.md') if p.is_file())
    return files


def check_links(md: Path) -> list[str]:
    issues: list[str] = []
    text = md.read_text(encoding='utf-8')
    rel_md = md.relative_to(ROOT).as_posix()

    for m in LINK_RE.finditer(text):
        target = m.group(1).strip().split(' ', 1)[0]
        if not target or target.startswith(SKIP_SCHEMES):
            continue
        target = target.split('#', 1)[0].split('?', 1)[0]
        if not target:
            continue
        dest = (md.parent / target).resolve()
        if not dest.exists():
            issues.append(f'{rel_md}：連結目標不存在 → {target}')

    for m in CODE_PATH_RE.finditer(text):
        rel = m.group(1).rstrip('/')
        # 佔位字（例如 `pic/檔名`、`video/檔名`）不是真實路徑，略過
        if '*' in rel or '<' in rel or '檔名' in rel or '.' not in rel.rsplit('/', 1)[-1]:
            continue
        if not (ROOT / rel).exists():
            issues.append(f'{rel_md}：行內路徑不存在 → {rel}')

    return issues


def check_main_doc() -> list[str]:
    issues: list[str] = []
    if not MAIN_DOC.exists():
        return ['缺少主文件 網頁製作指南.md']
    text = MAIN_DOC.read_text(encoding='utf-8')
    for block in re.findall(r'```html\n(.*?)\n```', text, re.S):
        if '<!DOCTYPE html>' in block or '<html' in block:
            issues.append('網頁製作指南.md：仍內嵌完整 HTML 原始碼；請改為指向 index.html（附錄 A 不再貼全文）')
            break
    return issues


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    ap = argparse.ArgumentParser(description='檢查 Markdown 文件的相對連結與路徑參照')
    ap.add_argument('--pre-push', action='store_true', help='git pre-push hook 模式')
    args = ap.parse_args(argv)

    files = iter_markdown()
    issues: list[str] = []
    for md in files:
        issues += check_links(md)
    issues += check_main_doc()

    if issues:
        for it in issues:
            print(f'[文件檢查] {it}')
        print(f'[文件檢查] 未通過：{len(issues)} 個問題')
        return 1

    if args.pre_push:
        print(f'[文件檢查] 通過（{len(files)} 個 Markdown 檔）')
    else:
        print(f'[文件檢查] 通過：{len(files)} 個 Markdown 檔，連結與參照皆存在')
        for md in files:
            print(f'  - {md.relative_to(ROOT).as_posix()}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
