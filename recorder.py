#!/usr/bin/env python3
"""熱刺激実験の録画。時刻は全て time.monotonic_ns() の受信時刻。"""
from __future__ import annotations

import argparse
import bisect
import csv
import datetime as dt
import json
import math
import os
import sys
from pathlib import Path
import queue
import random
import re
import shutil
import subprocess
import threading
import time

if sys.platform == 'darwin':  # 許可は ffmpeg で先に確かめる。OpenCV は別スレッドで許可を聞くと失敗するので聞かせない
    os.environ.setdefault('OPENCV_AVFOUNDATION_SKIP_AUTH', '1')
import cv2
import numpy as np
import yaml

VERSION = '1.1.0'
BASE = Path(__file__).resolve().parent
APP_NAME = 'LarvaRig'
for _s in (sys.stdout, sys.stderr):  # Windows の既定の文字コードでも日本語の表示で止まらないように
    try:
        _s.reconfigure(errors='replace')
    except (AttributeError, ValueError):
        pass
# 準備のファイル（windows_setup）が ffmpeg を app の隣に置く。あればそれを先に使う。
for _ff in (BASE.parent / 'ffmpeg' / 'bin', BASE / 'ffmpeg' / 'bin'):
    if (_ff / ('ffmpeg.exe' if os.name == 'nt' else 'ffmpeg')).exists():
        os.environ['PATH'] = str(_ff) + os.pathsep + os.environ.get('PATH', '')
        break


def settings_path():
    """PC ごとの設定（保存先など）。コードを最新にしても消えない場所に置く。"""
    if os.environ.get('LARVA_RIG_SETTINGS'):
        return Path(os.environ['LARVA_RIG_SETTINGS'])
    if os.name == 'nt':
        base = Path(os.environ.get('APPDATA') or Path.home() / 'AppData' / 'Roaming')
    elif sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Application Support'
    else:
        base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return base / APP_NAME / 'settings.json'


def load_settings():
    try:
        return json.loads(settings_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def save_settings(**values):
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, {**load_settings(), **values})


def code_version():
    """いま動いているコードの版（update.py が書く VERSION.txt の commit）。"""
    try:
        return (BASE / 'VERSION.txt').read_text(encoding='utf-8').split()[0]
    except (OSError, IndexError):
        return None


def ensure_lists(root):
    """系統と実験者の一覧は保存先に置く（コードを最新にしても上書きされない）。無ければ例を写す。"""
    path = Path(root) / 'genotypes.yaml'
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BASE / 'genotypes.example.yaml', path)
    return path


def open_in_editor(path):
    if os.name == 'nt':
        os.startfile(str(path))  # noqa: 使えるのは Windows だけ
    else:
        subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', str(path)])


def atomic_json(path, value, private=False):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        if private:
            os.chmod(tmp, 0o600)
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load_config(path):
    config = yaml.safe_load(Path(path).read_text(encoding='utf-8'))
    for key in ('genotypes', 'experimenters'):
        values = config.get(key) if isinstance(config, dict) else None
        if not isinstance(values, list) or not values or any(not isinstance(v, str) or not v.strip() for v in values):
            raise ValueError(f'{key}: 空でない文字列の一覧を指定してください')
        if len(set(values)) != len(values):
            raise ValueError(f'{key}: 重複があります')
    return config


def blind_codes(root, date, genotypes):
    # exFAT などで権限を守れない保存先では、NOCI_RIG_KEYS_ROOT でキーを PC 側に分けられる。
    folder = Path(os.environ['NOCI_RIG_KEYS_ROOT']) if os.environ.get('NOCI_RIG_KEYS_ROOT') else root / 'keys'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / f'{date}.json'
    # 同時起動で日別キーを上書きしない。
    lock = folder / f'{date}.lock'
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        missing = [g for g in genotypes if g not in data.values()]
        random.SystemRandom().shuffle(missing)
        for g in missing:
            data[f'G{len(data) + 1}'] = g
        atomic_json(path, data, private=True)
        return {g: code for code, g in data.items()}
    finally:
        os.close(fd)
        lock.unlink()


def genotype_tag(name):
    """ファイル名に入れる系統名。区切りの _ と空白は - に、使えない文字も - にする（+ は残す）。"""
    tag = re.sub(r'[^A-Za-z0-9+.\-]+', '-', name.strip()).strip('-')
    if not tag:
        raise ValueError('系統名にファイル名に使える文字がありません: ' + name)
    return tag


def safe_name(name):
    name = re.sub(r'[^\w-]', '_', name.strip(), flags=re.UNICODE).strip('_')
    # Windows の末尾ドット・予約名は固定stemの一部なので発生しない。
    if not name:
        raise ValueError('実験者名を選択してください')
    return name[:64]


def next_larva(root, date):
    ids = []
    for p in (root / 'raw' / date).glob('*'):
        m = re.search(r'_ID_L(\d+)_Exp_', p.name) or re.fullmatch(r'\.L(\d+)\.reserved', p.name)
        if m:
            ids.append(int(m[1]))
    return max(ids, default=0) + 1


class Stats:
    def __init__(self):
        self.n = 0
        self.total = 0.0
        self.lo = self.hi = None

    def add(self, value):
        if value is not None:
            self.n += 1
            self.total += value
            self.lo = value if self.lo is None else min(value, self.lo)
            self.hi = value if self.hi is None else max(value, self.hi)

    def result(self):
        return dict(samples=self.n, mean=self.total / self.n, min=self.lo, max=self.hi) if self.n else None


class SerialLog:
    """センサーと映像はホスト受信時刻で対応付け。Arduino時計は生の値も残す。"""
    def __init__(self, path, port=None, simulate=False):
        self.port, self.simulate = port, simulate
        self.stop_event = threading.Event()
        self.stats = [Stats(), Stats(), Stats()]
        self.events = []
        self.error = None
        self.invalid = 0
        self.connected = False
        self.file = open(path, 'x', newline='', encoding='utf-8')
        self.csv = csv.writer(self.file)
        self.csv.writerow(['host_monotonic_ns', 'raw_line', 'valid'])
        self.thread = threading.Thread(target=self.run, daemon=True)

    def ingest(self, line, stamp=None):
        stamp = time.monotonic_ns() if stamp is None else stamp
        valid = False
        try:
            parts = line.strip().split(',')
            ms = int(parts[1])
            if not 0 <= ms <= 0xFFFFFFFF:
                raise ValueError('millis')
            if parts[0] == 'T' and len(parts) == 5:
                values = [float(x) for x in parts[2:]]
                for stat, value in zip(self.stats, values):
                    stat.add(value if math.isfinite(value) else None)
                valid = True
            elif parts[0] == 'P' and len(parts) == 3 and parts[2] in ('0', '1'):
                self.events.append(dict(arduino_ms=ms, host_monotonic_ns=stamp, pressed=parts[2] == '1'))
                valid = True
        except (ValueError, IndexError):
            pass
        self.csv.writerow([stamp, line.strip(), int(valid)])
        self.file.flush()
        self.invalid += not valid

    def run(self):
        connection = None
        try:
            if self.simulate:
                self.connected = True
                start = time.monotonic()
                previous = None
                while not self.stop_event.is_set():
                    elapsed = time.monotonic() - start
                    ms = int(elapsed * 1000) & 0xFFFFFFFF
                    pressed = int(0.4 <= elapsed % 2 < 0.9)
                    if pressed != previous:
                        self.ingest(f'P,{ms},{pressed}')
                        previous = pressed
                    self.ingest(f'T,{ms},{40 + math.sin(elapsed):.2f},24.5,55.0')
                    self.stop_event.wait(0.05)
            elif self.port:
                import serial
                connection = serial.serial_for_url(self.port, baudrate=115200, timeout=0.1)
                self.connected = True
                # readlineの断片を有効行として扱わない。異常な長さは捨てる。
                pending = b''
                while not self.stop_event.is_set():
                    data = connection.read_until(b'\n', 256)
                    pending += data
                    if pending.endswith(b'\n'):
                        self.ingest(pending.decode('ascii', errors='replace'))
                        pending = b''
                    elif len(pending) > 512:
                        self.ingest(pending.decode('ascii', errors='replace'))
                        pending = b''
        except Exception as exc:
            self.error = str(exc)
        finally:
            if connection:
                connection.close()

    def close(self):
        self.stop_event.set()
        self.thread.join()
        self.file.close()


class Source:
    def __init__(self, device='0', simulate=False, video=None, width=1920, height=1080, fps=60):
        self.cap = None
        self.proc = None
        self.simulate = simulate
        self.video = video
        self.attempts = []
        self.counter = 0
        self.deadline = None
        if simulate and not video:
            self.width, self.height, self.fps = width, height, fps
            self.description = 'synthetic'
            self.template = np.zeros((height, width, 3), np.uint8)
        elif video:
            self.cap = cv2.VideoCapture(str(video))
            if not self.cap.isOpened():
                raise RuntimeError('動画ファイルを開けません')
            self.width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            self.height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            self.fps = self.cap.get(cv2.CAP_PROP_FPS)
            self.description = str(video)
        elif sys.platform == 'darwin':
            self._open_mac(device)
        elif os.name == 'nt' and not device.isdigit():
            self._open_windows(device)
        else:
            device = find_capture_device() if device == 'auto' else device
            device_id = int(device) if device.isdigit() else device
            backend = cv2.CAP_DSHOW if os.name == 'nt' else cv2.CAP_AVFOUNDATION if sys.platform == 'darwin' else cv2.CAP_V4L2
            for requested in (60, 30):
                cap = cv2.VideoCapture(device_id, backend)
                if not cap.isOpened():
                    cap.release()
                    raise RuntimeError('カメラを開けません。デバイス番号・権限を確認してください')
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
                cap.set(cv2.CAP_PROP_FPS, requested)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                stamps, smalls = [], []
                for _ in range(24):
                    ok, frame = cap.read()
                    if not ok:
                        break
                    stamps.append(time.monotonic())
                    smalls.append(cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (160, 90)).astype(np.int16))
                if requested == 60 and repeated_fraction(smalls) > 0.3:  # 60 で受け取っても中身が 30 なら 30 にする
                    self.attempts.append(dict(requested_fps=60, repeated=True)); cap.release(); continue
                measured = (len(stamps) - 4) / (stamps[-1] - stamps[3]) if len(stamps) > 4 else 0
                reported = cap.get(cv2.CAP_PROP_FPS)
                self.attempts.append(dict(requested_fps=requested, reported_fps=reported, measured_fps=measured))
                if measured > 0 and (requested == 30 or measured >= 50):
                    self.cap = cap
                    self.height, self.width = frame.shape[:2]
                    # 計測値で59.94/29.97を丸めず、ドライバ値が妥当なら採用。
                    self.fps = reported if reported > 0 and abs(reported - measured) / measured < 0.2 else measured
                    self.description = f'{device} ({cap.getBackendName()})'
                    break
                cap.release()
            if self.cap is None:
                raise RuntimeError('カメラからフレームを取得できません')
        if not 0 < self.fps <= 500:
            self.close()
            raise ValueError('映像のfpsを取得できません')

    def read(self):
        if self.simulate or self.video:
            if self.deadline is None:
                self.deadline = time.monotonic()
            delay = self.deadline - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self.deadline += 1 / self.fps
        if self.simulate and not self.video:
            frame = self.template.copy()
            cv2.putText(frame, f'SIMULATION {self.counter}', (40, self.height // 2), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 2)
            pressed = 0.4 <= (self.counter / self.fps) % 2 < 0.9
            cv2.rectangle(frame, (10, 10), (60, 60), (0, 255, 0) if pressed else (30, 30, 30), -1)
            ok = True
        elif self.proc is not None:
            buf = self.proc.stdout.read(self.width * self.height * 3)
            ok = len(buf) == self.width * self.height * 3
            frame = np.frombuffer(buf, np.uint8).reshape(self.height, self.width, 3).copy() if ok else None
        else:
            ok, frame = self.cap.read()
        stamp = time.monotonic_ns()
        self.counter += 1
        return ok, frame, stamp

    def close(self):
        if self.cap:
            self.cap.release()
        if self.proc is not None:
            self.proc.kill(); self.proc.wait()
            self.proc = None

    def _open_mac(self, device):
        """Mac は OpenCV と ffmpeg でカメラの番号の付け方が違うので、ffmpeg に機器の名前を渡して受け取る。"""
        name = find_capture_device(want_name=True) if device == 'auto' else device
        ensure_mac_camera_permission(name)
        tries = [(r, ['-f', 'avfoundation', '-framerate', str(r), '-video_size', '1920x1080', '-i', f'{name}:none'])
                 for r in (60, 30)]
        if self._open_ffmpeg(tries, f'{name} (ffmpeg avfoundation)'):
            return
        raise RuntimeError('取り込み機から映像を受け取れません。USB を挿し直してください。')

    def _open_windows(self, device):
        """Windows も ffmpeg（DirectShow）に機器の名前を渡す。番号より取り違えが少なく、MJPEG の 1080p を選べる。"""
        name = find_capture_device(want_name=True) if device == 'auto' else device
        tries = []
        for r in (60, 30):
            for codec in (['-vcodec', 'mjpeg'], []):  # 取り込み機の多くは 1080p を MJPEG で出す。無ければ非圧縮で
                tries.append((r, ['-f', 'dshow', '-rtbufsize', '256M', *codec, '-video_size', '1920x1080',
                                  '-framerate', str(r), '-i', f'video={name}']))
        if self._open_ffmpeg(tries, f'{name} (ffmpeg dshow)'):
            return
        raise RuntimeError(WINDOWS_CAMERA_HELP)

    def _open_ffmpeg(self, tries, description):
        """ffmpeg で受け取ったコマを bgr24 で読む。60 で中身が 30 の水増しなら 30 にする。"""
        last_error = ''
        for requested, input_args in tries:
            cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', *input_args,
                   '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-']
            err = open(os.devnull, 'w') if sys.platform == 'darwin' else subprocess.PIPE
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, bufsize=1920 * 1080 * 3 * 4,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            self.proc, self.width, self.height = proc, 1920, 1080
            if err is subprocess.PIPE:  # 詰まらないよう、エラーの文は別スレッドで読み捨てつつ残す
                lines = []
                threading.Thread(target=lambda p=proc, l=lines: [l.append(x) for x in iter(p.stderr.readline, b'')],
                                 daemon=True).start()
            stamps, smalls = [], []
            for _ in range(24):
                ok, frame, _s = self.read()
                if not ok:
                    break
                stamps.append(time.monotonic())
                smalls.append(cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (160, 90)).astype(np.int16))
            measured = (len(stamps) - 4) / (stamps[-1] - stamps[3]) if len(stamps) > 4 else 0
            rep = repeated_fraction(smalls)
            self.attempts.append(dict(requested_fps=requested, input=input_args, measured_fps=measured, repeated=rep))
            if measured > 0 and (requested == 30 or (measured >= 50 and rep <= 0.3)):
                self.fps = float(requested)
                self.description = description
                self.counter = 0
                return True
            self.close()
            if err is subprocess.PIPE:
                time.sleep(0.1)
                last_error = b''.join(lines).decode('utf-8', 'replace').strip()[-300:]
                self.attempts[-1]['error'] = last_error
            else:
                err.close()
        return False


SKIP_CAMERAS = re.compile(r'facetime|iphone|ipad|desk view|capture screen|obs virtual|continuity|built-?in|内蔵'
                          r'|integrated|hd webcam|ir camera|windows hello|front|rear|droidcam|virtual|surface camera', re.I)
LIKE_CAPTURE = re.compile(r'usb|video|capture|hdmi|uvc|ms21|hagibis|cam link|elgato|gv-huvc', re.I)
WINDOWS_CAMERA_HELP = ('取り込み機から映像を受け取れません。次を確かめてください。\n'
                       '・取り込み機の USB を挿し直す（青い USB 3 の口がおすすめ）\n'
                       '・Zoom や Teams などカメラを使うアプリを閉じる\n'
                       '・Windows の「設定」→「プライバシーとセキュリティ」→「カメラ」で、'
                       '「カメラへのアクセス」と「デスクトップ アプリにカメラへのアクセスを許可する」をオンにする')


def dshow_video_devices(text):
    """ffmpeg -list_devices の出力から映像の機器の名前を取り出す（新旧どちらの書き方も）。"""
    names = []
    in_video = False
    for line in text.splitlines():
        if 'DirectShow video devices' in line:
            in_video = True; continue
        if 'DirectShow audio devices' in line:
            in_video = False; continue
        if 'Alternative name' in line:
            continue
        m = re.search(r'"([^"]+)"\s*\((video|audio|none)\)', line)
        if m:
            if m[2] == 'video':
                names.append(m[1])
            continue
        m = re.search(r'\]\s+"([^"]+)"\s*$', line)
        if m and in_video:
            names.append(m[1])
    return list(dict.fromkeys(names))


def pick_capture(names):
    cands = [n for n in names if not SKIP_CAMERAS.search(n)]
    best = [n for n in cands if LIKE_CAPTURE.search(n)] or cands
    return best[0] if best else None


def find_capture_device(want_name=False):
    """HDMI 取り込み機の番号を探す。Mac は ffmpeg の一覧から、内蔵カメラや iPhone を除いて選ぶ。"""
    if os.name == 'nt':
        out = subprocess.run(['ffmpeg', '-hide_banner', '-list_devices', 'true', '-f', 'dshow', '-i', 'dummy'],
                             capture_output=True, text=True, encoding='utf-8', errors='replace',
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stderr
        names = dshow_video_devices(out)
        name = pick_capture(names)
        if not name:
            raise RuntimeError('HDMI 取り込み機が見つかりません。USB を挿し直してください。見えた機器: '
                               + (', '.join(names) or 'なし'))
        print(f'カメラ: {name}（自動で選びました）', flush=True)
        return name if want_name else str(names.index(name))
    if sys.platform != 'darwin':
        return '0'
    out = subprocess.run(['ffmpeg', '-hide_banner', '-f', 'avfoundation', '-list_devices', 'true', '-i', ''],
                         capture_output=True, text=True).stderr
    video = out.split('video devices:')[-1].split('audio devices:')[0]
    names = [(m.group(1), m.group(2).strip()) for m in re.finditer(r'\[(\d+)\]\s+(.+)', video)]
    cands = [(i, n) for i, n in names if not SKIP_CAMERAS.search(n)]
    best = [c for c in cands if LIKE_CAPTURE.search(c[1])] or cands
    if not best:
        raise RuntimeError('HDMI 取り込み機が見つかりません。USB を挿し直してください。見えた機器: ' + ', '.join(n for _, n in names))
    print(f'カメラ: {best[0][1]}（自動で選びました）', flush=True)
    return best[0][1] if want_name else best[0][0]


def ensure_mac_camera_permission(device):
    """Mac のカメラの許可を先に確かめる。OpenCV は別スレッドから許可の画面を出せないので、ffmpeg で 1 コマ読んで画面を出させる。"""
    r = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'avfoundation', '-framerate', '30',
                        '-i', f'{device}:none', '-frames:v', '1', '-f', 'null', '-'], capture_output=True, text=True, timeout=60)
    if r.returncode != 0 and re.search(r'not authori[sz]ed|permission|denied', r.stderr, re.I):
        raise RuntimeError('カメラを使う許可がありません。「システム設定」→「プライバシーとセキュリティ」→「カメラ」で'
                           '「ターミナル」をオンにし、ターミナルを ⌘Q で終了してから、もう一度開いてください。')


def repeated_fraction(smalls):
    """続くコマが前とほぼ同じ割合（取り込み機が 30 のカメラを 60 に水増ししている時に高くなる）。"""
    if len(smalls) < 6:
        return 0.0
    d = np.array([np.abs(b - a).mean() for a, b in zip(smalls, smalls[1:])])
    return float(np.mean(d < max(0.3, np.median(d) * 0.2)))


class Encoder:
    def __init__(self, path, source):
        self.items = queue.Queue(maxsize=16)
        self.error = None
        self.times = []
        self.capture_indices = []
        self.log = open(path.with_suffix('.ffmpeg.log'), 'x', encoding='utf-8')
        self.stamps_file = open(path.with_suffix('.frames.csv'), 'x', newline='', encoding='utf-8')
        self.csv = csv.writer(self.stamps_file)
        self.csv.writerow(['frame_index', 'host_monotonic_ns', 'capture_index'])
        cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'warning', '-nostdin', '-n',
               '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{source.width}x{source.height}',
               '-r', str(source.fps), '-i', 'pipe:0', '-an',
               *(['-c:v', 'h264_videotoolbox', '-b:v', '40M'] if sys.platform == 'darwin'  # Mac は専用回路で圧縮（CPU を空ける）
                 else ['-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '18', '-threads', '2']),
               '-pix_fmt', 'yuv420p', str(path)]
        self.command = cmd
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=self.log)
        except Exception:
            self.log.close()
            self.stamps_file.close()
            raise
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        try:
            while True:
                item = self.items.get()
                if item is None:
                    break
                frame, stamp, capture_index = item
                self.proc.stdin.write(frame.tobytes())
                self.csv.writerow([len(self.times), stamp, capture_index])
                self.stamps_file.flush()
                self.times.append(stamp)
                self.capture_indices.append(capture_index)
        except Exception as exc:
            self.error = str(exc)
        finally:
            try:
                self.proc.stdin.close()
            except OSError as exc:
                self.error = str(exc)
            if self.proc.wait() != 0:
                self.error = self.error or 'ffmpeg が異常終了しました'
            self.stamps_file.close()
            self.log.close()

    def submit(self, frame, stamp, index):
        if self.error:
            raise RuntimeError(self.error)
        try:
            self.items.put_nowait((frame, stamp, index))
            return True
        except queue.Full:
            return False

    def close(self):
        while self.thread.is_alive():
            try:
                self.items.put(None, timeout=0.1)
                break
            except queue.Full:
                pass
        self.thread.join()


def video_frame_count(path):
    result = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_packets',
                             '-show_entries', 'stream=nb_read_packets', '-of', 'json', str(path)],
                            capture_output=True, text=True, check=True)
    return int(json.loads(result.stdout)['streams'][0]['nb_read_packets'])


def record(args, info, larva, stop=None, preview=None, source=None):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        raise RuntimeError('ffmpeg と ffprobe をインストールしてください')
    root = args.root.resolve()
    date = dt.date.today().strftime('%Y.%m.%d')
    blind = getattr(args, 'blind', False)
    # 元の記録には系統名をそのまま入れる。系統を隠すのは印付けの段階だけ。--blind で前の匿名コードに戻せる。
    code = blind_codes(root, date, args.config_data['genotypes'])[info['genotype']] if blind else genotype_tag(info['genotype'])
    folder = root / 'raw' / date
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{date}_Heat_rig1_Genotype_{code}_ID_L{larva:02d}_Exp_{safe_name(info['experimenter'])}"
    # 日付内のIDを系統・実験者によらず一意にする。予約は失敗時にも残して上書きを防ぐ。
    reservation = folder / f'.L{larva:02d}.reserved'
    fd = os.open(reservation, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    path = folder / f'{stem}.mkv'
    if any(folder.glob(stem + '.*')):
        raise FileExistsError('同じ幼虫IDの記録があります。「次の幼虫」を押してください')
    stop = stop or threading.Event()
    shared = source is not None  # 画面が先に開いたカメラをそのまま使う（録る前から映すため）
    encoder = serial_log = None
    error = None
    captured = dropped = gap_estimate = 0
    first = last = None
    started = time.monotonic_ns()
    wall_start = dt.datetime.now().astimezone().isoformat()
    try:
        source = source or Source(args.device, args.simulate, args.video, args.width, args.height, args.fps)
        encoder = Encoder(path, source)
        serial_log = SerialLog(path.with_suffix('.serial.csv'), args.serial, args.simulate and not args.no_serial)
        serial_log.thread.start()
        started = time.monotonic_ns()
        end = time.monotonic() + args.duration if args.duration else math.inf
        while not stop.is_set() and time.monotonic() < end:
            ok, frame, stamp = source.read()
            if not ok:
                if not args.video:
                    raise RuntimeError('カメラの映像が途切れました')
                break
            if last is not None:
                gap_estimate += max(0, round((stamp - last) / 1e9 * source.fps) - 1)
            if first is None:
                first = stamp
            last = stamp
            if not encoder.submit(frame, stamp, captured):
                dropped += 1
            captured += 1
            if preview and captured % max(1, round(source.fps / 10)) == 0:
                preview(cv2.resize(frame, (640, 360)))
    except (Exception, KeyboardInterrupt) as exc:
        # Ctrl+C でもコンテナを閉じてJSONを残す。
        error = str(exc)
        if isinstance(exc, KeyboardInterrupt):
            error = '操作により中断しました'
    finally:
        if source and not shared:
            source.close()
        if serial_log:
            serial_log.close()
        if encoder:
            encoder.close()
            error = error or encoder.error
    finished = time.monotonic_ns()
    times = encoder.times if encoder else []
    events = [] if serial_log and serial_log.connected else None
    if events is not None:
        for event in serial_log.events:
            if not times or not times[0] <= event['host_monotonic_ns'] <= times[-1]:
                event['camera_frame'] = None
                event['frame_time_delta_ms'] = None
            else:
                idx = bisect.bisect_left(times, event['host_monotonic_ns'])
                idx = min((max(0, idx - 1), min(len(times) - 1, idx)), key=lambda i: abs(times[i] - event['host_monotonic_ns']))
                event['camera_frame'] = idx
                event['frame_time_delta_ms'] = (times[idx] - event['host_monotonic_ns']) / 1e6
            events.append(event)
    verified = None
    if path.exists():
        try:
            verified = video_frame_count(path)
            if verified != len(times):
                error = error or f'保存フレーム数不一致: 動画={verified}, CSV={len(times)}'
        except Exception as exc:
            error = error or f'動画の検証に失敗: {exc}'
    probe, room, humidity = [s.result() for s in serial_log.stats] if serial_log else [None] * 3
    metadata = dict(
        rig_id='rig1', assay='Heat', genotype_code=code, **({} if blind else {'genotype': info['genotype']}), larva_id=f'L{larva:02d}', individual_id=f'L{larva:02d}',
        experimenter=info['experimenter'], stage=info['stage'], age=blank(info.get('age')), feed=info['feed'], note=info['note'],
        feeding_time=blank(info.get('feeding_time')), probe_setpoint=blank(info.get('probe_setpoint')),
        rearing_temperature=blank(info.get('rearing_temperature')),
        probe_temperature_summary=probe, room_temperature_summary=room, humidity_summary=humidity,
        temperature=room['mean'] if room else None, humidity=humidity['mean'] if humidity else None,
        fps=source.fps if source else None, recording_fps=source.fps if source else None,
        measured_capture_fps=(captured - 1) * 1e9 / (last - first) if captured > 1 and last > first else None,
        resolution=[source.width, source.height] if source else None,
        capture_device=source.description if source else args.device,
        capture_attempts=source.attempts if source else [],
        captured_frames=captured, recorded_frames=len(times), verified_video_frames=verified,
        dropped_frames=dropped, device_dropped_frames=None, estimated_missing_frames=gap_estimate,
        drop_measurement='dropped_frames=application queue overflow only; device loss unknown; gaps estimated from host intervals',
        encoder=('ffmpeg h264_videotoolbox 40M' if sys.platform == 'darwin' else 'ffmpeg libx264 ultrafast CRF 18'), encoder_command=encoder.command if encoder else None,
        pedal_events=events, serial_connected=serial_log.connected if serial_log else False,
        serial_error=serial_log.error if serial_log else None, invalid_serial_lines=serial_log.invalid if serial_log else 0,
        software_version=VERSION, software_commit=code_version(), platform=sys.platform, simulated=args.simulate, source_video=str(args.video) if args.video else None,
        started_at=wall_start, start_monotonic_ns=started, stop_monotonic_ns=finished,
        clock='host time.monotonic_ns; frame read completion and serial line receipt; no hardware synchronization',
        status='error' if error else ('empty' if not times else 'complete'), error=error,
    )
    atomic_json(path.with_suffix('.json'), metadata)
    if error:
        raise RuntimeError(f'{error}\n記録: {path.with_suffix(".json")}')
    if not times:
        raise RuntimeError('フレームがありません。JSONを確認してください')
    return path, metadata


def gui(args):
    try:
        import tkinter as tk
        from tkinter import ttk, messagebox
        from PIL import Image, ImageTk
    except ImportError as exc:
        raise RuntimeError('TkとPillowをインストールしてください。SETUP.md を参照してください') from exc
    if os.name == 'nt':
        try:  # 画面の拡大（125 % など）でぼやけないように
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    window = tk.Tk()
    window.title('幼虫の録画')
    window.configure(bg=UI['bg'])
    blind = getattr(args, 'blind', False)
    face = 'Yu Gothic UI' if os.name == 'nt' else ''
    big, mid, small = (face, 22, 'bold'), (face, 15), (face, 12)
    preferences = args.root / 'preferences.json'
    saved = json.loads(preferences.read_text(encoding='utf-8')) if preferences.exists() else {}
    config = args.config_data
    today = lambda: dt.date.today().strftime('%Y.%m.%d')
    state = dict(larva=next_larva(args.root, today()), running=False, ready=False, closing=False,
                 blind=False, date=dt.date.today(), started=None, source=None, camera_error=None)
    stop_event, pause_live, quit_live = threading.Event(), threading.Event(), threading.Event()
    results, frames = queue.Queue(), queue.Queue(maxsize=1)

    # ---- 左：入力・映像・ボタン ----
    left = tk.Frame(window, bg=UI['bg']); left.grid(row=0, column=0, sticky='nsew', padx=12, pady=10)
    right = tk.Frame(window, bg=UI['panel']); right.grid(row=0, column=1, sticky='nsew', padx=(0, 12), pady=10)
    window.columnconfigure(0, weight=1); window.rowconfigure(0, weight=1)

    form = tk.Frame(left, bg=UI['bg']); form.grid(row=0, column=0, sticky='ew')
    fields, controls = {}, []
    style = ttk.Style(window)
    style.configure('Big.TCombobox', padding=4)
    window.option_add('*TCombobox*Listbox.font', mid)
    history = saved.get('history', {})

    def add_row(parent, row, key, label, options, default, free=False):
        # 選ぶ形。free の欄は一覧にない値も書ける（書いた値は次から一覧に出る）。前回の値を覚える。
        tk.Label(parent, text=label, font=mid, bg=UI['bg'], fg=UI['ink']).grid(row=row, column=0, sticky='w', padx=(0, 12), pady=3)
        opts = list(dict.fromkeys(options + (history.get(key, []) if free else [])))
        value = saved.get(key, default) if (key != 'genotype' or not blind) else options[0]
        if value not in opts and not free:
            value = default if default in opts else opts[0]
        fields[key] = tk.StringVar(value=value)
        control = ttk.Combobox(parent, textvariable=fields[key], values=opts, state='normal' if free else 'readonly',
                               width=28, font=mid, style='Big.TCombobox')
        control.free = free
        control.grid(row=row, column=1, sticky='ew', pady=3)
        controls.append(control)

    add_row(form, 0, 'experimenter', '実験者', config['experimenters'], config['experimenters'][0])
    add_row(form, 1, 'genotype', '系統', config['genotypes'], config['genotypes'][0])
    add_row(form, 2, 'stage', '段階', STAGES, 'L3')
    add_row(form, 3, 'feed', '餌', FEEDS, 'standard food', free=True)
    add_row(form, 4, 'feeding_time', '餌の時間', FEED_TIMES, '-', free=True)
    add_row(form, 5, 'probe_setpoint', 'プローブの温度', PROBE_TEMPS, '46.0 °C', free=True)
    add_row(form, 6, 'note', 'その他', [], '', free=True)
    more = tk.Frame(form, bg=UI['bg'])
    add_row(more, 0, 'age', '日齢', AGES, '-', free=True)
    add_row(more, 1, 'rearing_temperature', '飼育の温度', REARING_TEMPS, '25 °C', free=True)
    more.columnconfigure(1, weight=1); more.columnconfigure(0, minsize=170)
    more_btn = tk.Label(form, text='▸ 詳しく（日齢・飼育の温度）', font=small, bg=UI['bg'], fg=UI['sub'], cursor='hand2')
    more_btn.grid(row=7, column=0, columnspan=2, sticky='w', pady=(2, 0))

    def toggle_more(_=None):
        if more.winfo_ismapped():
            more.grid_remove(); more_btn.config(text='▸ 詳しく（日齢・飼育の温度）')
        else:
            more.grid(row=8, column=0, columnspan=2, sticky='ew'); more_btn.config(text='▾ 詳しく（日齢・飼育の温度）')
    more_btn.bind('<Button-1>', toggle_more)
    form.columnconfigure(1, weight=1); form.columnconfigure(0, minsize=170)

    head = tk.Frame(left, bg=UI['bg']); head.grid(row=1, column=0, sticky='ew', pady=(10, 4))
    larva_label = tk.Label(head, font=big, bg=UI['bg'], fg=UI['ink']); larva_label.pack(side='left')
    rec_label = tk.Label(head, font=big, bg=UI['bg']); rec_label.pack(side='right')
    image_label = tk.Label(left, text='カメラを開いています…', font=mid, width=64, height=18, bg='black', fg='white')
    image_label.grid(row=2, column=0, sticky='nsew')
    status = tk.StringVar()
    status_label = tk.Label(left, textvariable=status, font=mid, wraplength=760, justify='left', bg=UI['bg'], fg=UI['ink'])
    status_label.grid(row=3, column=0, sticky='w', pady=6)

    def make_button(parent, text, color, command):
        # macOS の Tk はボタンの色を無視するので、色つきのラベルをボタンとして使う。
        b = tk.Label(parent, text=text, font=big, bg=color, fg='white', padx=18, pady=10, cursor='hand2')
        b.color, b.enabled, b.command = color, True, command
        b.bind('<Button-1>', lambda e: b.enabled and b.command())
        return b

    def set_enabled(b, on):
        b.enabled = on
        b.config(bg=b.color if on else UI['off'], fg='white' if on else '#f2f2f2', cursor='hand2' if on else 'arrow')

    buttons = tk.Frame(left, bg=UI['bg']); buttons.grid(row=4, column=0, sticky='ew', pady=(4, 0))
    start_button = make_button(buttons, '● 録画開始', UI['rec'], lambda: start())
    stop_button = make_button(buttons, '■ 停止', UI['stop'], stop_event.set)
    start_button.pack(side='left', expand=True, fill='x', padx=(0, 6)); stop_button.pack(side='left', expand=True, fill='x', padx=(6, 0))
    quick_row = tk.Frame(left, bg=UI['bg']); quick_row.grid(row=5, column=0, sticky='ew', pady=(6, 0))
    quick_buttons = []
    for key, label, outcome in QUICK:
        b = tk.Label(quick_row, text=f"{'r/0' if key == 'r' else key}  {label}", font=mid, bg=UI['quick'], fg='white', padx=10, pady=6, cursor='hand2')
        b.color, b.enabled, b.command = UI['quick'], False, (lambda k=key: quick(k))
        b.bind('<Button-1>', lambda e, b=b: b.enabled and b.command())
        b.pack(side='left', expand=True, fill='x', padx=3)
        quick_buttons.append(b)
    auto_next = tk.BooleanVar(value=bool(saved.get('auto_next', True)))  # 既定で続けて録る
    tk.Checkbutton(quick_row, text='続けて録る', variable=auto_next, font=small, bg=UI['bg'],
                   command=lambda: window.focus_set()).pack(side='left', padx=(8, 0))
    left.columnconfigure(0, weight=1); left.rowconfigure(2, weight=1)

    # ---- 右：カメラ・保存先・今日の一覧 ----
    tk.Label(right, text='カメラ', font=('', 13, 'bold'), bg=UI['panel'], fg=UI['ink']).pack(anchor='w', padx=10, pady=(10, 0))
    cam_label = tk.Label(right, text='…', font=small, bg=UI['panel'], fg=UI['ink'], justify='left', wraplength=330)
    cam_label.pack(anchor='w', padx=10)
    tk.Label(right, text='保存先', font=('', 13, 'bold'), bg=UI['panel'], fg=UI['ink']).pack(anchor='w', padx=10, pady=(8, 0))
    disk_label = tk.Label(right, font=small, bg=UI['panel'], justify='left', wraplength=330); disk_label.pack(anchor='w', padx=10)
    tk.Label(right, text='今日の録画', font=('', 13, 'bold'), bg=UI['panel'], fg=UI['ink']).pack(anchor='w', padx=10, pady=(10, 2))
    counts_label = tk.Label(right, font=small, bg=UI['panel'], fg=UI['ink'], justify='left', wraplength=330); counts_label.pack(anchor='w', padx=10)
    style.configure('Today.Treeview', font=small, rowheight=24)
    style.configure('Today.Treeview.Heading', font=('', 11, 'bold'))
    table = ttk.Treeview(right, columns=('id', 'geno', 'len', 'resp', 'drop'), show='headings', height=14, style='Today.Treeview')
    for col, text, w in (('id', '番号', 46), ('geno', '系統', 96), ('len', '長さ', 50), ('resp', '反応', 76), ('drop', '抜け', 56)):
        table.heading(col, text=text); table.column(col, width=w, anchor='w')
    table.tag_configure('bad', foreground=UI['rec'])
    table.pack(fill='both', expand=True, padx=10, pady=(4, 10))

    def refresh_today():
        table.delete(*table.get_children())
        per = {}
        for meta_path in sorted((args.root / 'raw' / today()).glob('*.json')):
            try:
                m = json.loads(meta_path.read_text(encoding='utf-8'))
            except Exception:
                continue
            geno = m.get('genotype') or m.get('genotype_code') or '?'
            fps = m.get('recording_fps') or m.get('fps') or 0
            n = m.get('recorded_frames') or 0
            drop = (m.get('dropped_frames') or 0) + (m.get('estimated_missing_frames') or 0)
            secs = n / fps if fps else 0
            ok = m.get('status') == 'complete'
            per[geno] = per.get(geno, 0) + (1 if ok else 0)
            quick = (m.get('quick_outcome') or {}).get('label', '')
            table.insert('', 'end', values=(m.get('larva_id', '?'), geno, f'{int(secs) // 60}:{int(secs) % 60:02d}', quick,
                                            (f'{drop}' + ('' if drop == 0 else '（多め）' if drop > max(3, n * 0.01) else '')) if ok else '失敗'),
                         tags=() if ok and drop <= max(3, n * 0.01) else ('bad',))
        kids = table.get_children()
        if kids:
            table.see(kids[-1])
        counts_label.config(text='　'.join(f'{g}: {c} 本' for g, c in sorted(per.items())) or 'まだありません')

    def refresh_disk():
        try:
            free = shutil.disk_usage(args.root if args.root.exists() else args.root.parent).free / 1e9
            disk_label.config(text=f'{args.root}\n空き {free:.0f} GB' + ('　※空きが少なくなっています' if free < 20 else ''),
                              fg=UI['rec'] if free < 20 else UI['ink'])
        except Exception as exc:
            disk_label.config(text=f'{args.root}\n空きを確かめられません（{exc}）', fg=UI['rec'])

    # ---- カメラ（録る前から映す） ----
    def preview(frame):
        try:
            frames.get_nowait()
        except queue.Empty:
            pass
        try:
            frames.put_nowait(frame)
        except queue.Full:
            pass

    def live():
        try:
            state['source'] = Source(args.device, args.simulate, args.video, args.width, args.height, args.fps)
        except Exception as exc:
            state['camera_error'] = str(exc)
            return
        src, k = state['source'], 0
        while not quit_live.is_set():
            if pause_live.is_set():  # 録画中は録画の処理がカメラを読む
                time.sleep(0.02)
                continue
            state['live_reading'] = True
            ok, frame, _ = src.read()
            state['live_reading'] = False
            if not ok:
                state['camera_error'] = 'カメラの映像が途切れました。USB を挿し直してから「カメラを開き直す」を押してください。'
                return
            k += 1
            if k % max(1, round(src.fps / 15)) == 0:
                preview(cv2.resize(frame, (640, 360)))

    def open_camera():
        state['camera_error'] = None
        cam_label.config(text='カメラを開いています…', fg=UI['ink'])
        threading.Thread(target=live, daemon=True).start()

    def link(text, command):
        l = tk.Label(right, text=text, font=small, bg=UI['panel'], fg=UI['link'], cursor='hand2')
        l.bind('<Button-1>', lambda e: (not state['running']) and command())
        l.pack(anchor='w', padx=10)
        return l

    def change_root():
        from tkinter import filedialog
        folder = filedialog.askdirectory(title='録画の保存先を選んでください', initialdir=str(args.root))
        if folder:
            save_settings(root=folder)
            messagebox.showinfo('保存先', f'次に開いた時から、ここに保存します。\n{folder}')

    def edit_lists():
        path = getattr(args, 'config', None) or ensure_lists(args.root)
        try:
            open_in_editor(path)
        except Exception as exc:
            messagebox.showerror('一覧', f'開けませんでした：{exc}\n{path}')
            return
        messagebox.showinfo('一覧', f'系統と実験者の一覧を開きました。\n直して保存したら、この画面を閉じて開き直してください。\n{path}')

    tk.Frame(right, height=8, bg=UI['panel']).pack()
    link('保存先を変える', change_root)
    link('系統と実験者の一覧を直す', edit_lists)
    version = code_version()
    tk.Label(right, text=f"版 {VERSION}" + (f"（{version[:7]}）" if version else ''), font=(face, 10), bg=UI['panel'],
             fg=UI['sub']).pack(anchor='w', padx=10, pady=(4, 8))
    reopen = tk.Label(right, text='カメラを開き直す', font=small, bg=UI['off'], fg='white', padx=8, pady=4, cursor='hand2')
    reopen.bind('<Button-1>', lambda e: (not state['running']) and reopen_camera())

    def reopen_camera():
        quit_live.set(); time.sleep(0.2)
        if state['source']:
            state['source'].close(); state['source'] = None
        quit_live.clear(); reopen.pack_forget(); open_camera()

    # ---- 状態の表示 ----
    def refresh():
        cam_ok = state['source'] is not None and not state['camera_error']
        set_enabled(start_button, cam_ok and not state['running'])
        set_enabled(stop_button, state['running'])
        for b in quick_buttons:
            set_enabled(b, state['running'])
        for c in controls:
            c.config(state='disabled' if state['running'] else ('normal' if getattr(c, 'free', True) else 'readonly'))
        larva_label.config(text=f"幼虫 L{state['larva']:02d}" + ('' if blind else f"　{fields['genotype'].get()}"))

    def tick():
        if state['running'] and state['started']:
            if status.get().startswith('録画を始めています'):
                status.set('')
            secs = int(time.monotonic() - state['started'])
            rec_label.config(text=f'● 録画中 {secs // 60}:{secs % 60:02d}', fg=UI['rec'] if secs % 2 == 0 else UI['rec2'])
        elif state['running']:
            rec_label.config(text='● 準備中…', fg=UI['sub'])
        else:
            rec_label.config(text='')
        if state['source'] is not None and not state['camera_error']:
            s = state['source']
            cam_label.config(text=f'{s.description}\n{s.width}×{s.height}・{s.fps:g} fps', fg=UI['ink'])
        elif state['camera_error']:
            cam_label.config(text=state['camera_error'], fg=UI['rec'])
            if not reopen.winfo_ismapped():
                reopen.pack(anchor='w', padx=10, pady=4)
            image_label.config(text='カメラが映りません', image='')
            image_label.image = None
        refresh()
        window.after(500, tick)

    def start():
        if state['running'] or state['source'] is None:
            return
        info = {k: v.get() for k, v in fields.items()}
        if info['genotype'] not in config['genotypes']:
            messagebox.showerror('設定', '系統を選んでください')
            return
        if state['date'] != dt.date.today():
            state['date'] = dt.date.today()
            state['larva'] = next_larva(args.root, today())
        state['larva'] = max(state['larva'], next_larva(args.root, today()))
        args.root.mkdir(parents=True, exist_ok=True)
        for key in ('feed', 'feeding_time', 'probe_setpoint', 'age', 'rearing_temperature', 'note'):
            v = info.get(key, '').strip()
            if v and v != '-':
                history[key] = [v] + [x for x in history.get(key, []) if x != v][:19]
        atomic_json(preferences, {**{k: v for k, v in info.items() if k != 'genotype' or not blind}, 'history': history})
        if blind:  # 匿名で録る時だけ、系統の名称は開始後に表示しない
            fields['genotype'].set('（記録中は非表示）')
            state['blind'] = True
        pause_live.set()
        for _ in range(50):  # 映すための読み込みが終わるのを待ってから、録画の処理にカメラを渡す
            if not state.get('live_reading'):
                break
            time.sleep(0.01)
        state.update(running=True, ready=False, started=None)
        stop_event.clear()
        window.focus_set()
        status.set('録画を始めています…')
        status_label.config(fg=UI['ink'])
        refresh()

        def record_preview(frame):
            if state['started'] is None:
                state['started'] = time.monotonic()
            preview(frame)

        def work():
            try:
                results.put(('ok', record(args, info, state['larva'], stop_event, record_preview, state['source'])))
            except Exception as exc:
                results.put(('error', str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def toggle(event):
        if isinstance(window.focus_get(), (tk.Entry, ttk.Entry)) or getattr(window.focus_get(), 'free', False):
            return  # メモに空白を打つ時は録画を切り替えない
        if state['running']:
            stop_event.set()
        elif start_button.enabled:
            start()
        return 'break'

    def quick(key):
        # 録画中に反応を 1 キーで記録し、止めて保存し、次の幼虫へ（「続けて録る」なら次を録り始める）。
        if not state['running'] or state.get('quick'):
            return
        label, outcome = next((l, o) for k, l, o in QUICK if k == key)
        state['quick'] = dict(key=key, label=label, outcome=outcome, host_monotonic_ns=time.monotonic_ns())
        stop_event.set()

    def quick_key(event, key=None):
        if isinstance(window.focus_get(), (tk.Entry, ttk.Entry)) or getattr(window.focus_get(), 'free', False):
            return
        quick(key or event.char.lower())
        return 'break'

    def close():
        if state['running']:
            state['closing'] = True
            stop_event.set()
            status.set('保存を終えてから閉じます…')
        else:
            quit_live.set()
            if state['source']:
                state['source'].close()
            window.destroy()

    def poll():
        try:
            frame = frames.get_nowait()
            photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
            image_label.config(image=photo, width=640, height=360, text='')
            image_label.image = photo
        except queue.Empty:
            pass
        try:
            outcome, result = results.get_nowait()
            state['running'] = False
            pause_live.clear()
            if state['blind']:
                fields['genotype'].set(config['genotypes'][0])
                state['blind'] = False
            done = f"L{state['larva']:02d}"
            state['larva'] = max(state['larva'] + 1, next_larva(args.root, today()))  # 自動で次の幼虫へ
            if outcome == 'error':
                status.set(f'{done} は保存できませんでした：{result}')
                status_label.config(fg=UI['rec'])
                messagebox.showerror('録画エラー', result)
            else:
                path, meta = result
                if state.get('quick'):
                    meta['quick_outcome'] = add_quick_outcome(path, state['quick'])
                n, fps = meta['recorded_frames'], meta.get('recording_fps') or 1
                drop = meta['dropped_frames'] + meta['estimated_missing_frames']
                secs = int(n / fps)
                quality = '良好' if drop == 0 else '少しあり' if drop <= max(3, n * 0.01) else '多め（カメラとUSBを確かめてください）'
                q = meta.get('quick_outcome')
                status.set((f"{done} を保存しました（{secs // 60}:{secs % 60:02d}・{n} コマ・抜けたコマ {drop}：{quality}）"
                            + (f"　反応：{q['label']}" if q else '') + "\n"
                            + (f"Arduino: {meta['serial_error']}" if meta['serial_error'] else '')).rstrip())
                status_label.config(fg=UI['ink'] if drop <= max(3, n * 0.01) else UI['rec'])
            was_quick = state.pop('quick', None)
            refresh_today(); refresh_disk(); refresh()
            if state['closing']:
                close()
                return
            prefs = json.loads(preferences.read_text(encoding='utf-8')) if preferences.exists() else {}
            atomic_json(preferences, {**prefs, 'auto_next': auto_next.get()})
            if was_quick and auto_next.get() and outcome == 'ok':
                window.after(300, start)
        except queue.Empty:
            pass
        window.after(40, poll)

    fields['genotype'].trace_add('write', lambda *a: refresh())
    image_label.bind('<Button-1>', lambda e: window.focus_set())  # 映像を押すと入力を終えてスペースキーが効く
    for c in controls:
        c.bind('<Return>', lambda e: window.focus_set())
        c.bind('<<ComboboxSelected>>', lambda e: window.focus_set())
    window.bind('<space>', toggle)
    for key, _, _ in QUICK:
        window.bind(f'<KeyPress-{key}>', quick_key)
        if key.isalpha():
            window.bind(f'<KeyPress-{key.upper()}>', quick_key)
    # テンキー（Bluetooth のテンキーなど）：0 = 回転、1〜3 はそのまま、Enter = 停止
    for keysym, key in (('KP_0', 'r'), ('0', 'r'), ('KP_Insert', 'r'), ('KP_1', '1'), ('KP_End', '1'),
                        ('KP_2', '2'), ('KP_Down', '2'), ('KP_3', '3'), ('KP_Next', '3')):
        try:
            window.bind(f'<KeyPress-{keysym}>', lambda e, k=key: quick_key(e, k))
        except tk.TclError:
            pass
    for keysym in ('Return', 'KP_Enter'):
        try:
            window.bind(f'<KeyPress-{keysym}>', lambda e: (state['running'] and not getattr(window.focus_get(), 'free', False)
                                                          and not isinstance(window.focus_get(), (tk.Entry, ttk.Entry))
                                                          and stop_event.set()) or None)
        except tk.TclError:
            pass
    window.protocol('WM_DELETE_WINDOW', close)
    refresh_today(); refresh_disk(); open_camera(); refresh(); tick(); poll()
    window.mainloop()


STAGES = ['L3', 'L3 feeding', 'L3 wandering', 'L2', 'L1', 'unknown']
FEEDS = ['standard food', 'water', 'sucrose', 'yeast', 'AutoS', 'starved']
FEED_TIMES = ['-', '10 min', '30 min', '1 h', '2 h', '4 h', 'overnight']
PROBE_TEMPS = [f'{t:.1f} °C' for t in (45.0, 45.5, 46.0, 46.5, 47.0)]  # 45〜47 °C を 0.5 刻み
AGES = ['-', '72 h AEL', '96 h AEL', '120 h AEL']
REARING_TEMPS = ['25 °C', '18 °C', '29 °C']


QUICK = [('r', '回転', 'roll'), ('1', 'C字だけ', 'c_bend_only'), ('2', '無視', 'no_response'),
         ('3', '失敗', 'failed')]  # 3 = 壁へ行った・離れた・うまく当てられなかった


def add_quick_outcome(path, quick):
    """録画中に押した反応のキーを、押した時刻にいちばん近いコマの番号と一緒に記録（.json）へ足す。"""
    frames_csv = Path(path).with_suffix('.frames.csv')
    frame = None
    try:
        with open(frames_csv, newline='', encoding='utf-8') as f:
            stamps = [int(r['host_monotonic_ns']) for r in csv.DictReader(f)]
        if stamps:
            i = bisect.bisect_left(stamps, quick['host_monotonic_ns'])
            i = min(range(max(0, i - 1), min(len(stamps), i + 1)), key=lambda j: abs(stamps[j] - quick['host_monotonic_ns']))
            frame = i
            time_s = (stamps[i] - stamps[0]) / 1e9
    except Exception:
        time_s = None
    q = dict(key=quick['key'], label=quick['label'], outcome=quick['outcome'], frame_index=frame,
             time_s=round(time_s, 3) if time_s is not None else None,
             note='録画中に人が押したキー。押すまでの遅れを含む大まかな時刻')
    meta_path = Path(path).with_suffix('.json')
    meta = json.loads(meta_path.read_text(encoding='utf-8'))
    meta['quick_outcome'] = q
    atomic_json(meta_path, meta)
    return q


def blank(v):
    v = (v or '').strip()
    return None if v in ('', '-') else v


UI = dict(quick='#6d5c8a', bg='#f4f1ea', panel='#e8e3d8', ink='#2b2b2b', sub='#6b6b6b', rec='#c62828', rec2='#e57373',
          stop='#455a64', off='#b0aca4', link='#3b5f8a')


def choose_root(ask=True):
    """保存先：NOCI_ROOT → PC の設定 → （初めてなら）選ぶ画面 → このフォルダーの data。"""
    if os.environ.get('NOCI_ROOT'):
        return Path(os.environ['NOCI_ROOT'])
    saved = load_settings().get('root')
    if saved:
        if not Path(saved).exists():
            raise RuntimeError(f'保存先が見つかりません：{saved}\nHDD を挿してから開き直してください。'
                               f'保存先を変える時は {settings_path()} を消してください。')
        return Path(saved)
    if ask:
        try:
            import tkinter as tk
            from tkinter import filedialog, messagebox
            w = tk.Tk(); w.withdraw()
            messagebox.showinfo('幼虫の録画', '初めての起動です。録画を保存するフォルダーを選んでください。\n（外付けの HDD でもかまいません。あとで画面の右から変えられます）')
            folder = filedialog.askdirectory(title='録画の保存先を選んでください')
            w.destroy()
        except Exception:
            folder = ''
        if folder:
            save_settings(root=folder)
            return Path(folder)
    return BASE / 'data'


def main():
    parser = argparse.ArgumentParser(description='熱刺激実験の録画')
    parser.add_argument('--root', type=Path, help='保存先（省略時は NOCI_ROOT、次に PC の設定、最初は選ぶ画面）')
    parser.add_argument('--config', type=Path, help='系統と実験者の一覧（省略時は保存先の genotypes.yaml）')
    parser.add_argument('--device', default='auto', help='カメラ番号（auto で HDMI 取り込み機を自動で選ぶ）。Linuxでは /dev/videoN も可')
    parser.add_argument('--serial', help='例: /dev/ttyACM0 または COM3。省略するとArduinoなし')
    parser.add_argument('--no-serial', action='store_true', help='模擬センサーを無効にする')
    parser.add_argument('--simulate', action='store_true', help='模擬映像と模擬センサー')
    parser.add_argument('--video', type=Path, help='カメラの代わりに動画ファイルを等速入力')
    parser.add_argument('--headless', action='store_true', help='画面なしの動作確認')
    parser.add_argument('--duration', type=float, help='自動停止までの秒数')
    parser.add_argument('--fps', type=float, default=60, help='模擬映像のfps')
    parser.add_argument('--blind', action='store_true', help='系統名の代わりに匿名コード（G1…）でファイル名を付ける（前のやり方）')
    parser.add_argument('--width', type=int, default=1920, help='模擬映像の幅')
    parser.add_argument('--height', type=int, default=1080, help='模擬映像の高さ')
    parser.add_argument('--experimenter', help='画面なしで使用する実験者（一致する一覧項目）')
    parser.add_argument('--genotype', help='画面なしで使用する系統（一致する一覧項目）')
    parser.add_argument('--stage', default='L3')
    parser.add_argument('--feed', default='')
    parser.add_argument('--note', default='')
    args = parser.parse_args()
    if args.duration is not None and (not math.isfinite(args.duration) or args.duration <= 0):
        parser.error('--duration は正の有限値です')
    if not 0 < args.fps <= 500 or min(args.width, args.height) < 64 or args.width % 2 or args.height % 2:
        parser.error('模擬映像は正のfps、64以上の偶数の幅・高さを指定してください')
    if args.root is None:
        args.root = choose_root(ask=not args.headless and not args.simulate and not args.video)
    args.root = Path(args.root)
    args.config_data = load_config(args.config or ensure_lists(args.root))
    if args.no_serial:
        args.serial = None
    if args.headless:
        if not args.duration and not args.video:
            parser.error('--headless は --duration または --video が必要です')
        info = dict(experimenter=args.experimenter or args.config_data['experimenters'][0],
                    genotype=args.genotype or args.config_data['genotypes'][0], stage=args.stage, feed=args.feed, note=args.note)
        for key, config_key in [('experimenter', 'experimenters'), ('genotype', 'genotypes')]:
            if info[key] not in args.config_data[config_key]:
                parser.error(f'{key} は設定一覧から選んでください')
        larva = next_larva(args.root, dt.date.today().strftime('%Y.%m.%d'))
        path, meta = record(args, info, larva)
        print(f'保存: {path}\nフレーム={meta["recorded_frames"]}, 欠落={meta["dropped_frames"]}, 間隔からの推定={meta["estimated_missing_frames"]}')
    else:
        gui(args)


if __name__ == '__main__':
    try:
        main()
    except (Exception, KeyboardInterrupt) as exc:
        print(f'終了: {exc}', file=__import__('sys').stderr)
        raise SystemExit(1)
