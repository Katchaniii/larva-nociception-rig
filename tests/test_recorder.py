"""実際に動画を保存し、フレーム・時刻・センサーの対応を検証する。"""
import argparse
import csv
import itertools
import datetime as dt
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import cv2
import numpy as np
import recorder as r


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = {'genotypes': ['secret-a', 'secret-b'], 'experimenters': ['Tester']}
        self.args = argparse.Namespace(root=self.root, config_data=self.config, device='0',
            simulate=True, video=None, width=320, height=240, fps=30, serial=None,
            no_serial=False, duration=1.2)
        self.info = dict(genotype='secret-a', experimenter='Tester', stage='3齢', feed='food', note='test')
        self.date = dt.date.today().strftime('%Y.%m.%d')

    def tearDown(self):
        self.tmp.cleanup()

    def test_recording_and_serial_alignment(self):
        self.args.blind = True  # 匿名コードで録る前のやり方（--blind）
        path, meta = r.record(self.args, self.info, 1)
        with path.with_suffix('.frames.csv').open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(meta['status'], 'complete')
        self.assertEqual(len(rows), meta['recorded_frames'])
        self.assertEqual(r.video_frame_count(path), len(rows))
        self.assertGreater(len(rows), 25)
        times = [int(row['host_monotonic_ns']) for row in rows]
        self.assertTrue(all(a < b for a, b in zip(times, times[1:])))
        self.assertEqual(meta['dropped_frames'], 0)
        self.assertEqual(meta['temperature'], 24.5)
        presses = [e for e in meta['pedal_events'] if e['pressed']]
        self.assertTrue(presses)
        for e in presses:
            self.assertIsNotNone(e['camera_frame'])
            self.assertLess(abs(e['frame_time_delta_ms']), 1000 / 30)
        public = path.with_suffix('.json').read_text(encoding='utf-8')
        self.assertNotIn('secret-a', public)
        self.assertNotIn('secret-b', public)
        key = json.loads((self.root / 'keys' / f'{self.date}.json').read_text(encoding='utf-8'))
        self.assertEqual(key[meta['genotype_code']], 'secret-a')
        self.assertEqual(r.next_larva(self.root, self.date), 2)
        with self.assertRaises(FileExistsError):
            r.record(self.args, self.info, 1)

    def test_genotype_name_in_file_by_default(self):
        self.args.duration = .15
        self.info['genotype'] = 'secret-a'
        path, meta = r.record(self.args, self.info, 1)
        self.assertIn('_Genotype_secret-a_ID_L01_', path.name)
        self.assertEqual(meta['genotype'], 'secret-a')
        self.assertFalse((self.root / 'keys').exists())
        self.assertEqual(r.genotype_tag('+ kir'), '+-kir')
        self.assertEqual(r.genotype_tag('ABC1 kir'), 'ABC1-kir')
        self.assertEqual(r.genotype_tag('w_1118'), 'w-1118')

    def test_no_arduino(self):
        self.args.duration = .15
        self.args.no_serial = True
        _, meta = r.record(self.args, self.info, 1)
        for field in ('temperature', 'humidity', 'probe_temperature_summary', 'pedal_events'):
            self.assertIsNone(meta[field])
        self.assertFalse(meta['serial_connected'])

    def test_missing_arduino_preserves_video(self):
        self.args.duration = .15
        self.args.no_serial = True
        self.args.serial = '/nonexistent/noci-serial'
        _, meta = r.record(self.args, self.info, 1)
        self.assertEqual(meta['status'], 'complete')
        self.assertTrue(meta['serial_error'])
        self.assertIsNone(meta['pedal_events'])

    def test_failed_capture_leaves_json_and_reservation(self):
        with patch.object(r, 'Source', side_effect=RuntimeError('camera disconnected')):
            with self.assertRaisesRegex(RuntimeError, 'camera disconnected'):
                r.record(self.args, self.info, 1)
        path = next((self.root / 'raw' / self.date).glob('*.json'))
        self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['status'], 'error')
        self.assertEqual(r.next_larva(self.root, self.date), 2)

    def test_interrupt_finalizes(self):
        with patch.object(r.Source, 'read', side_effect=KeyboardInterrupt):
            with self.assertRaisesRegex(RuntimeError, '中断'):
                r.record(self.args, self.info, 1)
        path = next((self.root / 'raw' / self.date).glob('*.json'))
        self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['status'], 'error')

    def test_encoder_failure_leaves_error(self):
        with patch.object(r.Encoder, 'submit', side_effect=RuntimeError('disk full')):
            with self.assertRaisesRegex(RuntimeError, 'disk full'):
                r.record(self.args, self.info, 1)
        path = next((self.root / 'raw' / self.date).glob('*.json'))
        self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['status'], 'error')

    def test_queue_loss_is_reported(self):
        self.args.duration = .25
        original = r.Encoder.submit
        def sometimes(encoder, frame, stamp, idx):
            return False if idx == 2 else original(encoder, frame, stamp, idx)
        with patch.object(r.Encoder, 'submit', sometimes):
            _, meta = r.record(self.args, self.info, 1)
        self.assertEqual(meta['dropped_frames'], 1)
        self.assertEqual(meta['captured_frames'] - meta['recorded_frames'], 1)

    def test_blind_key_is_stable_when_configuration_grows(self):
        a = r.blind_codes(self.root, self.date, ['A', 'B'])
        b = r.blind_codes(self.root, self.date, ['B', 'C', 'A'])
        self.assertEqual(a['A'], b['A'])
        self.assertEqual(a['B'], b['B'])
        self.assertEqual(b['C'], 'G3')

    def test_corrupt_sensor_lines_and_rollover(self):
        log = r.SerialLog(self.root / 'serial.csv')
        for line in ['T,4294967295,42,nan,50', 'P,4294967295,1', 'P,0,0',
                     'T,1,nan,24,inf', 'garbage', 'P,3,7', 'T,-1,3,4,5']:
            log.ingest(line)
        log.file.close()
        self.assertEqual(log.invalid, 3)
        self.assertEqual(log.stats[0].result()['mean'], 42)
        self.assertEqual(log.stats[1].result()['mean'], 24)
        self.assertEqual(log.stats[2].result()['mean'], 50)
        self.assertEqual([e['pressed'] for e in log.events], [True, False])

    def test_real_serial_loopback(self):
        import serial
        connection = serial.serial_for_url('loop://', timeout=.1)
        log = r.SerialLog(self.root / 'loop.csv', port='loop://')
        with patch('serial.serial_for_url', return_value=connection):
            log.thread.start()
            connection.write(b'T,50,41,25,60\nP,51,1\n')
            deadline = time.monotonic() + 2
            while not log.events and time.monotonic() < deadline:
                time.sleep(.01)
            log.close()
        self.assertEqual(log.stats[0].result()['mean'], 41)
        self.assertTrue(log.events[0]['pressed'])

    def test_file_source(self):
        video = self.root / 'input.avi'
        writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*'MJPG'), 30, (320, 240))
        self.assertTrue(writer.isOpened())
        for i in range(12):
            writer.write(np.full((240, 320, 3), i * 10, np.uint8))
        writer.release()
        self.args.video = video
        self.args.simulate = False
        self.args.duration = None
        _, meta = r.record(self.args, self.info, 1)
        self.assertEqual(meta['recorded_frames'], 12)
        self.assertIsNone(meta['pedal_events'])

    def test_camera_falls_back_to_30(self):
        class Camera:
            def isOpened(self): return True
            def set(self, *args): return True
            def get(self, prop): return 30
            def getBackendName(self): return 'fake'
            def read(self): return True, np.zeros((1080, 1920, 3), np.uint8)
            def release(self): pass
        stamps = (i / 30 for i in itertools.count())  # ほかのスレッドも時刻を読むので尽きないように
        with patch.object(r.cv2, 'VideoCapture', side_effect=lambda *a: Camera()), patch.object(r.time, 'monotonic', side_effect=lambda: next(stamps)):
            source = r.Source()
        self.assertEqual(source.fps, 30)
        self.assertEqual([a['requested_fps'] for a in source.attempts], [60, 30])
        source.close()


if __name__ == '__main__':
    unittest.main()
