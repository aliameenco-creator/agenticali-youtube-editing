"""Run: python -m unittest discover -s editor -p 'test_*.py' -v"""
import os
import sys
import tempfile
import subprocess
import time
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import render
import app
import sync as edit   # the offset finder (was scripts/edit.py)


class SyncTests(unittest.TestCase):
    def test_positive_negative_and_inverted_audio(self):
        source = np.random.default_rng(7).normal(0, 1000, 24 * edit.SR).astype(np.float32)
        delay = int(0.375 * edit.SR)
        for sign in (1, -1):
            offset, _ = edit.verified_offset(np.pad(source, (delay, 0)), sign * source)
            self.assertAlmostEqual(offset, .375, places=3)
        offset, _ = edit.verified_offset(source, np.pad(source, (delay, 0)))
        self.assertAlmostEqual(offset, -.375, places=3)

    def test_silent_and_unrelated_audio_rejected(self):
        rng = np.random.default_rng(4)
        with self.assertRaises(ValueError):
            edit.verified_offset(np.zeros(edit.SR * 5), np.zeros(edit.SR * 5))
        with self.assertRaises(ValueError):
            edit.verified_offset(rng.normal(0, 1000, edit.SR * 12), rng.normal(0, 1000, edit.SR * 12))


class MediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.video = os.path.join(cls.tmp.name, 'source.mp4')
        cls.ffmpeg = render.find_ffmpeg()
        subprocess.run([cls.ffmpeg, '-y', '-v', 'error', '-f', 'lavfi', '-i',
            'testsrc2=size=320x180:rate=30:duration=4', '-f', 'lavfi', '-i',
            r'aevalsrc=if(between(t\,1\,2)\,0\,0.3*sin(440*2*PI*t)):s=48000:d=4',
            '-c:v', 'libx264', '-c:a', 'aac', cls.video], check=True)
        app.PROJECT.update(video=cls.video, duration=4, fps=30, name='test', video_name='source.mp4', segments=[])
        # Never let test exports skew the real export-time estimate.
        cls.stats = patch.object(app, 'STATS_FILE', os.path.join(cls.tmp.name, 'stats.json'))
        cls.stats.start()

    @classmethod
    def tearDownClass(cls):
        cls.stats.stop()
        cls.tmp.cleanup()

    def test_pause_detection(self):
        result = app.auto_cut(app.AutoCutRequest())
        removed = [s for s in result['segments'] if not s['kept']]
        self.assertEqual(len(removed), 1)
        self.assertAlmostEqual(removed[0]['start'], 1, delta=.05)
        self.assertAlmostEqual(removed[0]['end'], 2, delta=.05)

    def test_cut_export_and_progress(self):
        output = os.path.join(self.tmp.name, 'cut.mp4')
        progress = []
        render.render(self.video, [(0, 1), (2, 4)], output, on_progress=progress.append)
        self.assertAlmostEqual(render.probe_av(output)[1], 3, delta=.15)
        self.assertEqual(progress[-1], 1)

    def test_uncut_avoids_encoder(self):
        output = os.path.join(self.tmp.name, 'copy.mp4')
        with patch.object(render, 'run_encode', side_effect=AssertionError('Should stream copy')):
            render.render(self.video, [(0, 4)], output)
        self.assertAlmostEqual(render.probe_av(output)[1], 4, delta=.1)

    def test_preview_cache_and_exact_cut_duration(self):
        request = app.PreviewRequest(ranges=[(0, 1), (2, 4)])
        result = app.prepare_preview(request)
        self.assertEqual(result['duration'], 3)
        key = result['url'].split('/')[-1]
        response = app.preview_media(key)
        self.assertAlmostEqual(render.probe_av(response.path)[1], 3, delta=.15)
        with patch.object(render, 'render', side_effect=AssertionError('Cache should avoid another render')):
            self.assertEqual(app.prepare_preview(request), result)

    def test_preview_rejects_overlaps_and_out_of_bounds(self):
        for ranges in [[(0, 3), (2, 4)], [(0, 9)], [(-1, 2)]]:
            with self.assertRaises(app.HTTPException):
                app.prepare_preview(app.PreviewRequest(ranges=ranges))

    def test_stitched_job_and_atomic_output(self):
        output = os.path.join(self.tmp.name, 'final.mp4')
        app.RENDER.update(percent=0, active=True)
        app.RENDER_LOCK.acquire()
        app._render_job(self.video, [(0, 1), (2, 4)],
            [{'kind': 'edit'}, {'kind': 'file', 'path': self.video}], 0, False, output, self.tmp.name)
        self.assertEqual(app.RENDER['phase'], 'done', app.RENDER.get('error'))
        self.assertEqual(app.RENDER['percent'], 100)
        self.assertAlmostEqual(render.probe_av(output)[1], 7, delta=.2)
        self.assertFalse(app.RENDER_LOCK.locked())

    def test_hook_then_edit_in_one_encode(self):
        output = os.path.join(self.tmp.name, 'hooked.mp4')
        calls = []
        real = render.run_encode
        def counting(*args, **kwargs):
            calls.append(1)
            return real(*args, **kwargs)
        with patch.object(render, 'run_encode', side_effect=counting), \
                patch.object(render, 'stitch', side_effect=AssertionError('No second encode')):
            render.render_sequence(self.video, [(0, 1), (2, 4)],
                [{'kind': 'file', 'path': self.video}, {'kind': 'edit'}], output, 320, 180, 30)
        self.assertEqual(len(calls), 1)
        self.assertAlmostEqual(render.probe_av(output)[1], 7, delta=.2)

    def test_task_progress_and_eta(self):
        update = app.task_progress('unit', 'Unit task')
        update(.5)
        listed = {t['name']: t for t in app.tasks()['tasks']}
        self.assertEqual(listed['unit']['percent'], 50)
        self.assertTrue(listed['unit']['active'])
        app.task_finish('unit')
        listed = {t['name']: t for t in app.tasks()['tasks']}
        self.assertFalse(listed['unit']['active'])
        self.assertEqual(listed['unit']['percent'], 100)

    def test_waveform_reports_progress(self):
        seen = []
        peaks = app.compute_peaks(self.video, 4, seen.append)
        self.assertTrue(peaks)
        self.assertTrue(seen and 0 < seen[-1] <= .99)

    def test_filmstrip_sprite(self):
        seen = []
        film = app.build_filmstrip(self.video, 4, seen.append)
        self.assertEqual(film['count'], 8)
        self.assertTrue(seen)
        key = film['url'].rsplit('/', 1)[1]
        self.assertTrue(os.path.isfile(app.filmstrip_img(key).path))

    def test_hook_upload_lands_in_clips_hooks(self):
        from fastapi.testclient import TestClient
        with tempfile.TemporaryDirectory() as clips, \
                patch.object(app, 'HOOKS', os.path.join(clips, 'hooks')), \
                patch.object(app, 'CLIP_ROOTS', (clips,)), patch.object(app, 'CLIPS', clips):
            client = TestClient(app.app)
            with open(self.video, 'rb') as f:
                res = client.post('/upload?name=my hook.mp4', content=f.read())
            self.assertEqual(res.status_code, 200, res.text)
            info = res.json()
            self.assertTrue(info['path'].startswith(os.path.realpath(clips)))
            self.assertAlmostEqual(info['duration'], 4, delta=.1)
            bad = client.post('/upload?name=notes.txt', content=b'x')
            self.assertEqual(bad.status_code, 400)

    def test_clip_volume_and_mute_export(self):
        output = os.path.join(self.tmp.name, 'clipaudio.mp4')
        # clip 1 normal, clip 2 muted (the source tone plays in both ranges)
        render.render(self.video, [(0, 1, 0, 0, 0), (2.5, 3.5, -60, 0, 0)], output)
        raw = subprocess.run([self.ffmpeg, '-v', 'error', '-i', output, '-ac', '1', '-ar', '8000', '-f', 's16le', '-'],
                             capture_output=True).stdout
        pcm = np.frombuffer(raw, np.int16).astype(np.float32)
        first, second = pcm[800:7200], pcm[8800:15200]
        self.assertGreater(np.sqrt((first ** 2).mean()), 1000)
        self.assertLess(np.sqrt((second ** 2).mean()), 20)
        # clips with different audio settings are never merged into one cut
        merged = app.merge_kept([{'start': 0, 'end': 1, 'kept': True}, {'start': 1, 'end': 2, 'kept': True, 'vol': -6}])
        self.assertEqual(len(merged), 2)
        merged = app.merge_kept([{'start': 0, 'end': 1, 'kept': True}, {'start': 1, 'end': 2, 'kept': True}])
        self.assertEqual(len(merged), 1)

    def test_export_to_folder_overwrite_prompt_and_cancel(self):
        with tempfile.TemporaryDirectory() as dest:
            req = app.RenderRequest(segments=[{'start': 0, 'end': 2, 'kept': True}], name='to folder', folder=dest)
            self.assertEqual(app.do_render(req), {'started': True})
            for _ in range(200):
                if app.RENDER['done']:
                    break
                time.sleep(0.05)
            self.assertEqual(app.RENDER['phase'], 'done', app.RENDER.get('error'))
            target = os.path.join(dest, 'to folder.mp4')
            self.assertTrue(os.path.isfile(target))
            again = app.do_render(req)
            self.assertEqual(again.status_code, 409)       # asks before replacing
            # Cancel: nothing is written and the earlier file is untouched
            before = os.path.getmtime(target)
            app.RENDER_LOCK.acquire()
            app.RENDER.update(active=True, percent=0)
            app.RENDER_TOKEN['token'] = render.CancelToken()
            app.RENDER_TOKEN['token'].cancel()
            app._render_job(self.video, [(0, 2)], [{'kind': 'edit'}], 0, False, target, dest)
            self.assertTrue(app.RENDER['cancelled'])
            self.assertEqual(os.path.getmtime(target), before)
            self.assertEqual(sorted(os.listdir(dest)), ['to folder.mp4'])
            app.RENDER_TOKEN['token'] = None
            with self.assertRaises(app.HTTPException):
                app.do_render(app.RenderRequest(segments=req.segments, name='x', folder=os.path.join(dest, 'missing')))

    def test_short_mic_padding_preserves_video(self):
        output = os.path.join(self.tmp.name, 'padded.mp4')
        subprocess.run([self.ffmpeg, '-y', '-v', 'error', '-i', self.video,
            '-f', 'lavfi', '-i', 'sine=frequency=880:duration=1', '-map', '0:v:0', '-map', '1:a:0',
            '-af', 'adelay=500:all=1,apad', '-c:v', 'copy', '-c:a', 'aac', '-shortest', output], check=True)
        self.assertAlmostEqual(render.probe_av(output)[1], 4, delta=.15)


if __name__ == '__main__':
    unittest.main()
