"""Short synthetic colour and sine recording, no devices opened."""
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

import cv2
import numpy as np

from conference.recording import Recorder
from conference.layout import dual_view
from conference.core import Track


class RecordingTests(unittest.TestCase):
    def test_mp4_timebase_and_audio(self):
        with tempfile.TemporaryDirectory() as temp:
            rec = Recorder(Path(temp), start=0.)
            source = np.zeros((360,640,3), np.uint8)
            source[:,:320,2] = 210
            source[:,320:,1] = 185
            dual, _ = dual_view(source,Track(1,(.66,.2,.1,.2),0))
            try:
                for i in range(100):
                    pcm = np.zeros((960, 8), dtype=np.int16)
                    pcm[:,0] = np.rint(5000*np.sin(2*np.pi*440*(i*960+np.arange(960))/48000))
                    rec.submit("audio", .01+.02*i, pcm)
                    if i%2 == 0:
                        rec.submit("video", .02*i, dual)
                    time.sleep(.01)
            finally:
                rec.stop(2.)
            self.assertTrue(rec.done.wait(20))
            self.assertIsNone(rec.error, (rec.folder/"encoder.log").read_text())
            self.assertEqual(rec.drops,0)
            cap = cv2.VideoCapture(str(rec.path))
            try:
                self.assertEqual(cap.get(cv2.CAP_PROP_FRAME_COUNT),60)
                self.assertEqual(cap.get(cv2.CAP_PROP_FPS),30)
                ok, frame = cap.read()
                self.assertTrue(ok)
                self.assertEqual(frame.shape, (720,1280,3))
                self.assertGreater(frame[350,100,2],170)
                self.assertGreater(frame[350,1100,1],160)
            finally:
                cap.release()
            decoded = subprocess.check_output([rec.ffmpeg, "-v","error","-i",str(rec.path),
                                               "-vn","-f","s16le","-ac","1","-ar","48000","pipe:1"])
            samples = np.frombuffer(decoded, dtype="<i2")
            self.assertAlmostEqual(len(samples)/48000, 2., delta=.06)
            peak = np.argmax(abs(np.fft.rfft(samples[:48000])))
            self.assertAlmostEqual(peak,440, delta=1)
            rec.worker.join(2)
            self.assertFalse(rec.worker.is_alive())
