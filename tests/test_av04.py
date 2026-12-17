import json
import math
import os
from pathlib import Path
import tempfile
import unittest

import numpy as np

from conference.av04 import Array, Front, LAYOUT, bandpass, horizontal, read_layout
from conference.core import Direction, Track
from conference.focus import MouthMotion, Screen, Votes
from conference.native import NativeSRP
from conference.runtime import Audio, Presentation, Video


def acoustic(uv, pos):
    signal = np.random.default_rng(123).normal(0, .03, 2048)
    # Distance along a plane wave normal: positive dot product reaches a port earlier.
    gain = np.exp(2j*np.pi*np.fft.rfftfreq(2048)[:, None]*(pos@uv)*48000/343)
    wave = np.zeros((2048, 8))
    wave[:, :6] = np.fft.irfft(np.fft.rfft(signal)[:, None]*gain, axis=0)
    return wave


def observations():
    return [(0., a, .5+.68*a/math.sqrt(1-a*a)) for a in (-.44, -.23, 0., .23, .44)]


class GeometryTests(unittest.TestCase):
    def test_desk_poses_and_bounds(self):
        cfg = json.loads(LAYOUT.read_text())
        self.assertEqual(cfg["mechanical"]["B_minus_M_mm"], [0,-64,-8])
        self.assertIsNone(cfg["calibration"]["C_in_A_mm"])
        for p in cfg["desk"]["poses_if_fully_seated"]:
            a = math.radians(p["tilt_deg"])
            for key, s, n in [("M_DH_mm",51,23.6), ("B_DH_mm",115,15.6)]:
                expected = (p["slot_d_mm"]+s*math.sin(a)-n*math.cos(a),
                            14.5+s*math.cos(a)+n*math.sin(a))
                np.testing.assert_allclose(p[key], expected, atol=1e-4)
        loc = Front(Array.load())
        self.assertEqual(len(loc.pairs), 15)
        self.assertEqual({int(p[2][-1]) for p in loc.pairs}, {6,10,12})
        self.assertTrue(all(np.max(abs(p[3])) <= p[2][-1] for p in loc.pairs))

    def test_reorder_and_fail_closed(self):
        cfg = json.loads(LAYOUT.read_text())
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"geometry.json"
            for bad in ([0,0,2,3,4,5], [0,1,None,3,4,5], [0,1,2,3,4,6]):
                cfg["audio"]["channel_for_P0_to_P5"] = bad
                p.write_text(json.dumps(cfg))
                with self.assertRaises(ValueError):
                    read_layout(p)
            order = [3,1,4,5,0,2]
            cfg["audio"]["channel_for_P0_to_P5"] = order
            p.write_text(json.dumps(cfg))
            arr = read_layout(p)
            np.testing.assert_allclose(np.array(arr.positions)[order], Array.load().positions)
            self.assertEqual(arr.mapping, tuple(order))

    def test_frontal_plane_and_raised_speakers(self):
        loc = Front(Array.load())
        for uv in [(0,0), (-.48,.24), (.52,-.28), (0,.6)]:
            wave = acoustic(uv, loc.positions)
            _, est = loc.extract(bandpass(wave), loc.pairs, loc.channels)
            self.assertAlmostEqual(horizontal(uv), horizontal(est), delta=4.)
            np.testing.assert_allclose(est, uv, atol=.055)
            self.assertIsNone(loc.analyze(wave).angle)  # no physical map
        silent = np.zeros((2048,8))
        self.assertIsNone(loc.analyze(silent).uv)
        self.assertIsNone(loc.analyze(np.tile(wave[:, :1], (1,8))).uv)
        wave = acoustic((.31, -.14), loc.positions)
        before = loc.analyze(wave)
        wave[:, 6:] = 1.e4
        self.assertEqual(loc.analyze(wave).confidence, before.confidence)
        self.assertEqual(loc.analyze(wave).pairs, 15)

    @unittest.skipUnless(os.getenv("EE401_SRP_LIB"), "optional C++ library")
    def test_native_front_parity(self):
        loc = Front(Array.load())
        native = Front(Array.load(), native=NativeSRP(os.environ["EE401_SRP_LIB"]))
        for uv in [(.42, .04), (-.34, .28), (.08, -.36)]:
            wave = acoustic(uv, loc.positions)
            a, b = loc.analyze(wave), native.analyze(wave)
            self.assertAlmostEqual(a.confidence, b.confidence, places=8)
            self.assertEqual(a.uv, b.uv)

    def test_reject_rumble(self):
        noise = np.sin(2*np.pi*np.arange(2048)*48000/2048/48000)[:,None]
        self.assertLess(np.std(bandpass(noise)), .004)


class FusionTests(unittest.TestCase):
    def test_screen_rotation_held_out_and_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"screen.json"
            model = Screen.save(path, observations())
            self.assertEqual(model, Screen.load(path))
            self.assertAlmostEqual(model.x(horizontal([0.,.29],model.axis)), .706, delta=.005)
            self.assertIsNone(model.x(70))
            for bad in (observations()[:4], [(0,0,x/6) for x in range(5)],
                        observations()[:4]+[(0.,-.7,.89)]):
                with self.assertRaises(ValueError):
                    Screen.save(path,bad)
            self.assertEqual(model, Screen.load(path))

    def test_no_duplicate_audio_votes_or_silent_mouth_cut(self):
        v = Votes()
        t = Track(1,(.1,.3,.1,.2),0,.5)
        for i in range(6):
            self.assertIsNone(v.select(Direction(None,.9,15,0,uv=(0.,0.)),[t],i*.03,Screen()))
        for i in range(8):
            self.assertIsNone(v.select(Direction(None,0,0,1+i*.06),[t],1+i*.06,Screen()))

    def test_foreground_motion(self):
        rng = np.random.default_rng(11)
        gray = rng.integers(0, 255, (88,72), dtype=np.uint8)
        mouth = MouthMotion()
        for i in range(6):
            image = gray.copy()
            image[55:78, 18:54] = np.roll(image[55:78, 18:54], 2*(i%2), axis=0)
            m = mouth.measure(image, Track(1,(0,0,1,1), i*.07), (.5,.75))
            fixed = mouth.measure(gray, Track(2,(0,0,1,1), i*.07), (.5,.75))
        self.assertGreater(m,.2)
        self.assertLess(fixed,.05)

    def test_multiple_turns_and_release(self):
        for model in [Screen(), Screen.fit(observations())]:
            p = Presentation(model)
            p.mode, p.allow_provisional = "auto", True
            frame = np.zeros((360,640,3), np.uint8)
            for turn, who in enumerate((1,2,1,None)):
                for i in range(36):
                    t = (turn*36+i)*.06
                    people = tuple(Track(j, (x,.2,.12,.15), t, .35 if who==j else 0.)
                                   for j,x in enumerate([.19,.69],1))
                    uv = (0., -.34 if who==1 else .34) if who else None
                    d = Direction(None,.8,15,t,uv=uv)
                    p.update(Video(frame,people,t,30), Audio(d,None))
                self.assertEqual(p.target,who)
                if who:
                    self.assertLess(p.coordinates[2],400)
                else:
                    self.assertGreater(p.coordinates[2],590)


if __name__ == "__main__":
    unittest.main()
