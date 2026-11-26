"""Windows・Mac で配るための部分（機器の選び方・PC の設定・自動の更新）を確かめる。"""
import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recorder as r
import update as u

NEW_STYLE = '''[dshow @ 0000] "Integrated Camera" (video)
[dshow @ 0000]   Alternative name "@device_pnp_\\\\?\\usb#vid_04f2"
[dshow @ 0000] "USB3.0 Capture" (video)
[dshow @ 0000]   Alternative name "@device_pnp_\\\\?\\usb#vid_345f"
[dshow @ 0000] "Microphone (Realtek(R) Audio)" (audio)
dummy: Immediate exit requested'''
OLD_STYLE = '''[dshow @ 0000] DirectShow video devices (some may be both video and audio devices)
[dshow @ 0000]  "HD Webcam"
[dshow @ 0000]     Alternative name "@device_pnp_x"
[dshow @ 0000]  "Hagibis Video"
[dshow @ 0000] DirectShow audio devices
[dshow @ 0000]  "Hagibis Audio"'''


class DeviceTests(unittest.TestCase):
    def test_new_style_list(self):
        names = r.dshow_video_devices(NEW_STYLE)
        self.assertEqual(names, ['Integrated Camera', 'USB3.0 Capture'])
        self.assertEqual(r.pick_capture(names), 'USB3.0 Capture')

    def test_old_style_list(self):
        names = r.dshow_video_devices(OLD_STYLE)
        self.assertEqual(names, ['HD Webcam', 'Hagibis Video'])
        self.assertEqual(r.pick_capture(names), 'Hagibis Video')

    def test_only_webcam_is_not_picked(self):
        self.assertIsNone(r.pick_capture(['Integrated Camera', 'HD Webcam']))

    def test_unknown_capture_name_is_used(self):
        self.assertEqual(r.pick_capture(['Integrated Camera', 'XYZ 4K60']), 'XYZ 4K60')


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {'LARVA_RIG_SETTINGS': str(Path(self.tmp.name) / 's' / 'settings.json')})
        self.env.start()
        os.environ.pop('NOCI_ROOT', None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_saved_root_is_used(self):
        r.save_settings(root=self.tmp.name)
        self.assertEqual(r.choose_root(ask=False), Path(self.tmp.name))

    def test_missing_saved_root_stops(self):
        r.save_settings(root=str(Path(self.tmp.name) / 'unplugged-hdd'))
        with self.assertRaises(RuntimeError):
            r.choose_root(ask=False)

    def test_env_wins(self):
        r.save_settings(root=self.tmp.name)
        with patch.dict(os.environ, {'NOCI_ROOT': '/elsewhere'}):
            self.assertEqual(r.choose_root(ask=False), Path('/elsewhere'))

    def test_default_without_settings(self):
        self.assertEqual(r.choose_root(ask=False), r.BASE / 'data')

    def test_lists_are_copied_once(self):
        root = Path(self.tmp.name) / 'root'
        path = r.ensure_lists(root)
        self.assertEqual(r.load_config(path)['experimenters'], ['YourName'])
        path.write_text('genotypes: [A]\nexperimenters: [Me]\n', encoding='utf-8')
        self.assertEqual(r.load_config(r.ensure_lists(root))['genotypes'], ['A'])


def fake_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for name, text in files.items():
            z.writestr('larva-nociception-rig-abc/' + name, text)
    return buf.getvalue()


class UpdateTests(unittest.TestCase):
    def test_install_replaces_code_and_keeps_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'recorder.py').write_text('old')
            (base / 'requirements.txt').write_text('a')
            (base / 'data').mkdir(); (base / 'data' / 'x.mkv').write_text('video')
            changed = u.install(fake_zip({'recorder.py': 'new', 'requirements.txt': 'a', 'tests/t.py': ''}), 'c0ffee', base)
            self.assertFalse(changed)
            self.assertEqual((base / 'recorder.py').read_text(encoding='utf-8'), 'new')
            self.assertEqual((base / 'data' / 'x.mkv').read_text(encoding='utf-8'), 'video')
            self.assertEqual((base / '.previous' / 'recorder.py').read_text(encoding='utf-8'), 'old')
            self.assertEqual((base / 'VERSION.txt').read_text(encoding='utf-8').strip(), 'c0ffee')
            self.assertTrue(u.install(fake_zip({'recorder.py': 'v3', 'requirements.txt': 'b'}), 'beef', base))

    def test_wrong_zip_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'recorder.py').write_text('old')
            with self.assertRaises(RuntimeError):
                u.install(fake_zip({'README.md': 'x'}), 'x', Path(tmp))
            self.assertEqual((Path(tmp) / 'recorder.py').read_text(encoding='utf-8'), 'old')

    def test_offline_keeps_current(self):
        with patch.object(u, 'latest_commit', side_effect=OSError('offline')), \
             patch.dict(os.environ, {}, clear=False), patch.object(u, 'BASE', Path(tempfile.gettempdir()) / 'no-git-here'):
            os.environ.pop('LARVA_RIG_NO_UPDATE', None)
            self.assertEqual(u.main(), 0)


if __name__ == '__main__':
    unittest.main()
