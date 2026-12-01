import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine import render


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.song = self.root / 'song.wav'
        self.song.touch()
        self.video = self.root / 'clip.mp4'
        self.video.touch()
        self.manifest = self.root / 'manifest.json'
        self.output = self.root / 'output'

    def rows(self, rows):
        self.manifest.write_text(json.dumps(rows))
        return render(self.manifest, self.song, self.output, duration=5)

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            render(self.manifest, self.song, self.output, limit=0)
        with self.assertRaises(ValueError):
            self.rows({})

    def test_rights_and_invalid_offsets(self):
        with patch('engine.subprocess.run') as call:
            self.assertEqual(self.rows([
                {'video': 'missing.mp4', 'rights_confirmed': False},
                {'video': str(self.video), 'rights_confirmed': True, 'start': -1},
            ]), [])
            call.assert_not_called()

    def test_failed_render_removes_partial_file(self):
        def fail(args, **kwargs):
            Path(args[-1]).touch()
            raise subprocess.CalledProcessError(1, args)
        with patch('engine.subprocess.run', side_effect=fail):
            result = self.rows([{'video': str(self.video), 'rights_confirmed': True}])
        self.assertEqual(result[0]['status'], 'failed')
        self.assertEqual(list(self.output.glob('*.mp4')), [])

    def test_synthetic_render_and_duplicate_handling(self):
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                        'color=c=blue:s=160x240:r=10:d=5', '-c:v', 'libx264',
                        '-pix_fmt', 'yuv420p', str(self.video)], check=True, timeout=30)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                        'sine=frequency=440:duration=5', str(self.song)], check=True, timeout=30)
        row = {'video': str(self.video), 'rights_confirmed': True, 'start': 0}
        result = self.rows([row, row])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['status'], 'rendered', result)
        probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error',
                           '-show_streams', '-show_format', '-of', 'json', result[0]['file']], timeout=30))
        video = next(s for s in probe['streams'] if s['codec_type'] == 'video')
        self.assertEqual((video['width'], video['height']), (720, 1280))
        self.assertTrue(any(s['codec_type'] == 'audio' for s in probe['streams']))
        self.assertAlmostEqual(float(probe['format']['duration']), 5, delta=0.2)
        self.assertEqual(self.rows([row])[0]['status'], 'existing')
        self.assertEqual(json.loads((self.output / 'batch_report.json').read_text())[0]['status'], 'existing')


if __name__ == '__main__':
    unittest.main()
