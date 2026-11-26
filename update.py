#!/usr/bin/env python3
"""録画の道具を GitHub の最新版にする。起動のたびに start のファイルから呼ばれる。

- ネットにつながらない・GitHub が答えない時は、今の版のまま起動する（録画は止めない）。
- 保存先の録画・一覧（genotypes.yaml）・PC の設定には触らない。コードのファイルだけを入れ替える。
- git で取ってきたフォルダー（.git がある）では何もしない（開発する人のため）。
- 止めたい時は環境変数 LARVA_RIG_NO_UPDATE=1。
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = os.environ.get('LARVA_RIG_REPO', 'Katchaniii/larva-nociception-rig')
BRANCH = os.environ.get('LARVA_RIG_BRANCH', 'main')
BASE = Path(__file__).resolve().parent
for _s in (sys.stdout, sys.stderr):  # Windows の既定の文字コードでも日本語の表示で止まらないように
    try:
        _s.reconfigure(errors='replace')
    except (AttributeError, ValueError):
        pass
VERSION_FILE = BASE / 'VERSION.txt'
KEEP = {'VERSION.txt', 'data', '.previous', '__pycache__'}  # 入れ替えない物


def http(url, accept=None, timeout=8):
    req = urllib.request.Request(url, headers={'User-Agent': 'larva-rig-updater', **({'Accept': accept} if accept else {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def latest_commit():
    return http(f'https://api.github.com/repos/{REPO}/commits/{BRANCH}', 'application/vnd.github.sha').decode().strip()


def current_commit():
    try:
        return VERSION_FILE.read_text(encoding='utf-8').split()[0]
    except (OSError, IndexError):
        return None


def install(zip_bytes, commit, base=BASE):
    """zip の中身でコードを入れ替える。前の版は .previous に 1 つだけ残す。"""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z, tempfile.TemporaryDirectory() as tmp:
        z.extractall(tmp)
        tops = [p for p in Path(tmp).iterdir() if p.is_dir()]
        if len(tops) != 1 or not (tops[0] / 'recorder.py').exists():
            raise RuntimeError('届いた中身が録画の道具ではありません')
        new = tops[0]
        old_req = (base / 'requirements.txt').read_bytes() if (base / 'requirements.txt').exists() else b''
        prev = base / '.previous'
        shutil.rmtree(prev, ignore_errors=True)
        prev.mkdir()
        moved = []
        try:
            for item in list(base.iterdir()):
                if item.name in KEEP or item.name.startswith('.'):
                    continue
                shutil.move(str(item), str(prev / item.name))
                moved.append(item.name)
            for item in new.iterdir():
                if item.name in KEEP:
                    continue
                if (base / item.name).exists():  # .github など前から残る物
                    shutil.rmtree(base / item.name) if (base / item.name).is_dir() else (base / item.name).unlink()
                shutil.move(str(item), str(base / item.name))
        except Exception:
            for name in moved:  # 途中で失敗したら前の版に戻す
                if (base / name).exists():
                    shutil.rmtree(base / name) if (base / name).is_dir() else (base / name).unlink()
                shutil.move(str(prev / name), str(base / name))
            raise
        (base / 'VERSION.txt').write_text(commit + '\n', encoding='utf-8')
        return (base / 'requirements.txt').read_bytes() != old_req


def main():
    if os.environ.get('LARVA_RIG_NO_UPDATE') or (BASE / '.git').exists():
        return 0
    have = current_commit()
    try:
        want = latest_commit()
    except Exception:
        print('ネットにつながらないので、今の版のまま開きます。' + (f'（{have[:7]}）' if have else ''), flush=True)
        return 0
    if want == have:
        print(f'最新の版です（{want[:7]}）', flush=True)
        return 0
    print('新しい版を取ってきます…', flush=True)
    try:
        zip_bytes = http(f'https://codeload.github.com/{REPO}/zip/{want}', timeout=60)
        req_changed = install(zip_bytes, want)
    except Exception as exc:
        print(f'新しい版を入れられませんでした（{exc}）。今の版のまま開きます。', flush=True)
        return 0
    if req_changed:
        print('部品を入れ直します（少し時間がかかります）…', flush=True)
        r = subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-r', str(BASE / 'requirements.txt')])
        if r.returncode != 0:
            print('部品の入れ直しに失敗しました。ネットを確かめて、もう一度開いてください。', flush=True)
    print(f'最新の版にしました（{want[:7]}）', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
