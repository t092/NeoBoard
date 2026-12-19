#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""安裝本倉庫的 git pre-push hook（使用 tools/githooks 內的版本控制腳本）。

用法（在專案根目錄執行）：
  python tools/install_hook.py

它會執行：
  git config core.hooksPath tools/githooks
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    hook = ROOT / 'tools' / 'githooks' / 'pre-push'
    check = ROOT / 'tools' / 'check_media.py'
    for f in (hook, check):
        if not f.exists():
            print(f'[錯誤] 找不到 {f}', file=sys.stderr)
            return 1

    r = subprocess.run(
        ['git', '-C', str(ROOT), 'config', 'core.hooksPath', 'tools/githooks'],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
    )
    if r.returncode != 0:
        print('[錯誤] 無法設定 git core.hooksPath：', (r.stderr or '').strip(), file=sys.stderr)
        return 1

    try:
        os.chmod(hook, 0o755)
    except OSError:
        pass

    print('已安裝 pre-push hook：core.hooksPath = tools/githooks')
    print('之後 git push 前會自動執行：python tools/check_media.py --pre-push')
    print('略過檢查：git push --no-verify（不建議）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
