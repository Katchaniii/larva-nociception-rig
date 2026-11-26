"""録画の画面を実際に操作する（Tk の画面が要る。DISPLAY が無ければ飛ばす）。"""
import argparse
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recorder as r


# Windows の Tk はテンキーの名前（KP_0 など）を送れないので、同じ働きの数字と Enter で試す。
KEY = {k: (f'<KeyPress-{w}>' if sys.platform == 'win32' else f'<KeyPress-{k}>')
       for k, w in (('KP_0', '0'), ('KP_3', '3'), ('KP_Enter', 'Return'))}


def press(win):
    """キーを送る前に画面を前に出す（Windows は前に出ていない画面にキーを渡さない）。"""
    win.focus_force(); win.update()


@unittest.skipUnless(os.environ.get('DISPLAY') or sys.platform in ('darwin', 'win32'), '画面がありません')
class GuiTests(unittest.TestCase):
    def run_gui(self, blind, steps):
        import tkinter as tk
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = argparse.Namespace(root=root, config_data={'genotypes': ['secret-a', 'b b'], 'experimenters': ['Tester']},
                device='0', simulate=True, video=None, width=320, height=240, fps=30,
                serial=None, no_serial=False, duration=None, blind=blind)
            errors, orig = [], tk.Tk
            test = self

            class T(orig):
                def __init__(win, *a, **k):
                    super().__init__(*a, **k)
                    win.report_callback_exception = lambda *e: errors.append(e[1])
                    t = 0
                    for delay, fn in steps:
                        t += delay
                        win.after(t, lambda fn=fn: test.guarded(win, errors, fn, root))
                    win.after(t + 500, lambda: win.tk.call(win.protocol('WM_DELETE_WINDOW')))
                    win.after(20000, lambda: (errors.append(AssertionError('時間切れ')), win.destroy()))
            tk.Tk = T
            try:
                r.gui(args)
            finally:
                tk.Tk = orig
            if errors:
                raise errors[0]
            return root

    def guarded(self, win, errors, fn, root):
        try:
            fn(win, root)
        except BaseException as exc:
            errors.append(exc)
            win.destroy()

    @staticmethod
    def labels(win):
        out, stack = [], [win]
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            out.append(w)
        return out

    def button(self, win, text):
        import tkinter as tk
        return next(w for w in self.labels(win) if isinstance(w, tk.Label) and getattr(w, 'command', None) and w.cget('text') == text)

    def test_preview_before_recording_space_key_and_auto_next(self):
        import tkinter as tk
        from tkinter import ttk

        def before(win, root):  # 録る前から映像が映る
            self.assertTrue(any(isinstance(w, tk.Label) and w.cget('image') for w in self.labels(win)))
            self.assertTrue(self.button(win, '● 録画開始').enabled)
            press(win); win.event_generate('<space>')

        def during(win, root):
            self.assertTrue(self.button(win, '■ 停止').enabled)
            self.assertFalse(self.button(win, '● 録画開始').enabled)
            combo = [w for w in self.labels(win) if isinstance(w, ttk.Combobox)]
            self.assertTrue(all(str(c.cget('state')) == 'disabled' for c in combo))
            self.assertTrue(any(isinstance(w, tk.Label) and '録画中' in str(w.cget('text')) for w in self.labels(win)))
            self.button(win, '■ 停止').command()

        def after(win, root):  # 保存されて自動で次の番号へ・一覧に 1 行
            files = list(root.glob('raw/*/*.json'))
            self.assertEqual(len(files), 1)
            self.assertIn('_Genotype_secret-a_ID_L01_', files[0].name)
            self.assertTrue(any(isinstance(w, tk.Label) and str(w.cget('text')).startswith('幼虫 L02') for w in self.labels(win)))
            self.assertTrue(self.button(win, '● 録画開始').enabled)
            tables = [w for w in self.labels(win) if isinstance(w, ttk.Treeview)]
            self.assertEqual(len(tables[0].get_children()), 1)
        self.run_gui(False, [(1500, before), (1500, during), (2500, after)])

    def test_quick_outcome_key_saves_and_advances(self):
        import json
        import tkinter as tk
        from tkinter import ttk

        def go(win, root):
            press(win); win.event_generate('<space>')

        def press_r(win, root):
            self.assertTrue(any(isinstance(w, tk.Label) and '録画中' in str(w.cget('text')) for w in self.labels(win)))
            press(win); win.event_generate(KEY['KP_0'])  # テンキーの 0 = 回転

        def check(win, root):
            metas = [json.loads(p.read_text(encoding='utf-8')) for p in root.glob('raw/*/*.json')]
            self.assertEqual(len(metas), 1)
            q = metas[0]['quick_outcome']
            self.assertEqual((q['key'], q['outcome'], q['label']), ('r', 'roll', '回転'))
            self.assertIsNotNone(q['frame_index'])
            self.assertGreater(q['time_s'], 0.3)
            table = [w for w in self.labels(win) if isinstance(w, ttk.Treeview)][0]
            self.assertEqual(table.item(table.get_children()[0])['values'][3], '回転')
            self.assertTrue(self.button(win, '■ 停止').enabled)  # 既定で続けて録る：もう次（L02）を録っている

        def press_3(win, root):  # テンキーの 3
            press(win); win.event_generate(KEY['KP_3'])

        def auto(win, root):  # 失敗を記録して保存し、自動で次（L03）を録り始めている。止めるのはスペース
            names = sorted(p.name for p in root.glob('raw/*/*.json'))
            self.assertEqual(len(names), 2)
            self.assertTrue(self.button(win, '■ 停止').enabled)
            self.assertTrue(any(isinstance(w, tk.Label) and str(w.cget('text')).startswith('幼虫 L03') for w in self.labels(win)))
            press(win); win.event_generate(KEY['KP_Enter'])  # テンキーの Enter で停止

        def stopped(win, root):
            self.assertEqual(len(list(root.glob('raw/*/*.json'))), 3)
            self.assertFalse(self.button(win, '■ 停止').enabled)
        self.run_gui(False, [(1500, go), (1200, press_r), (2500, check), (1200, press_3), (2500, auto), (2500, stopped)])

    def test_blind_hides_genotype_while_recording(self):
        from tkinter import ttk

        def go(win, root):
            self.button(win, '● 録画開始').command()

        def check(win, root):
            combo = [w for w in self.labels(win) if isinstance(w, ttk.Combobox)][1]
            self.assertNotEqual(combo.get(), 'secret-a')
            self.button(win, '■ 停止').command()

        def done(win, root):
            self.assertTrue(list(root.glob('raw/*/*Genotype_G*_ID_L01_*.json')))
        self.run_gui(True, [(1500, go), (1200, check), (2500, done)])


if __name__ == '__main__':
    unittest.main()
