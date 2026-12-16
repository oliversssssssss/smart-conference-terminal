import json
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np
from scipy.io import wavfile

from conference.core import (Calibration, Direction, Localizer, Speaker, parse_channels,
                             Tracker, crop, correlate, geometry, match_face)
from conference.vad import Gate, evaluate, room_features, train
from conference.field import angle_trials, circular_error, speaker_trials


def wavefront(angle, snr=25, seed=19, dead=True, amplitude=0.12):
    rng = np.random.default_rng(seed)
    base = rng.normal(0, amplitude, 2048)
    rad = math.radians(angle)
    positions = geometry()
    advances = positions @ np.array([math.sin(rad), math.cos(rad)]) * 48000 / 343
    data = np.zeros((2048, 8))
    for i, shift in enumerate(advances):
        data[:, i] = np.fft.irfft(np.fft.rfft(base) *
            np.exp(2j * np.pi * np.fft.rfftfreq(len(base)) * shift))
    data[:, :6] += rng.normal(0, amplitude / 10 ** (snr / 20), (2048, 6))
    if dead:
        data[:, 2] = 0
    return data


class AudioTests(unittest.TestCase):
    def test_model_threshold_controls_runtime_rejection(self):
        dimension = room_features(np.zeros(2048)).size
        zeros = np.zeros(dimension).tolist()
        model = {"feature_set": "room", "threshold": .6, "mean": zeros,
                 "scale": np.ones(dimension).tolist(), "weights": zeros, "bias": 0.}
        pcm = wavefront(10, dead=False)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "gate.json"
            path.write_text(json.dumps(model), encoding="utf-8")
            strict = Localizer(gate=Gate.load(path)).analyze(pcm)
            model["threshold"] = .4
            path.write_text(json.dumps(model), encoding="utf-8")
            permissive = Localizer(gate=Gate.load(path)).analyze(pcm)
        self.assertEqual(strict.speech, .5)
        self.assertIsNone(strict.angle)
        self.assertIsNotNone(permissive.angle)

    def test_restored_channel_two_participates_and_explicit_mask_remains_supported(self):
        pcm = wavefront(20, dead=False)
        restored = Localizer().analyze(pcm)
        masked = Localizer(channels=(0, 1, 3, 4, 5)).analyze(pcm)
        self.assertEqual(restored.pairs, 15)
        self.assertEqual(masked.pairs, 10)
        self.assertAlmostEqual(restored.angle, 20, delta=4)
        self.assertEqual(parse_channels("0,1,2,3,4,5"), tuple(range(6)))
        for selection in ("0,0,1", "0,1", "0,1,6", "x,1,2", ""):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                parse_channels(selection)

    def test_signed_lag_and_mask(self):
        x = np.random.default_rng(11).normal(size=512)
        for lag in (-8, -4, 0, 4, 8):
            self.assertEqual(int(correlate(np.roll(x, lag), x, 8)[0]), lag)
        self.assertLessEqual(abs(correlate(np.roll(x, 17), x, 7)[0]), 7)

    def test_directions_under_noise_with_five_and_six_channels(self):
        for dead in (True, False):
            locator = Localizer(channels=(0, 1, 3, 4, 5) if dead else tuple(range(6)))
            for snr in (0, 10, 20):
                for angle in range(-180, 180, 30):
                    with self.subTest(dead=dead, snr=snr, angle=angle):
                        result = locator.analyze(wavefront(angle, snr, seed=angle+181+snr, dead=dead))
                        error = abs((result.angle - angle + 180) % 360 - 180)
                        self.assertLessEqual(error, 9)
                        self.assertEqual(result.pairs, 10 if dead else 15)

    def test_silence_and_missing_channels(self):
        loc = Localizer()
        self.assertIsNone(loc.analyze(np.zeros((2048, 8))).angle)
        self.assertIsNone(loc.analyze(np.ones((100, 2))).angle)
        stuck = np.zeros((2048, 8))
        stuck[:, 0] = wavefront(30)[:, 0]
        self.assertIsNone(loc.analyze(stuck).angle)

    def test_two_competing_wide_angles_do_not_produce_a_cut_candidate(self):
        loc = Localizer()
        for left, right in ((-35, 40), (-60, 60), (-20, 20), (-90, 90), (-110, 50), (0, 90)):
            with self.subTest(left=left, right=right):
                a = wavefront(left, seed=99)
                b = wavefront(right, seed=104)
                self.assertIsNotNone(loc.analyze(a).angle)
                self.assertIsNone(loc.analyze(a+b).angle)

    def test_trained_gate_evaluates_separate_seed(self):
        gate = train(count=250, seed=57)
        result = evaluate(gate, count=100, seed=58)
        self.assertGreater(result['balanced_accuracy'], .85)
        self.assertLess(gate.predict(np.zeros(2048)), .2)


class FusionTests(unittest.TestCase):
    def test_tracking_is_order_independent_and_expires(self):
        tracker = Tracker()
        first = tracker.update([(0.15, .2, .1, .2), (.65, .2, .12, .2)], 1)
        tracks = tracker.update([(.63, .2, .12, .2), (.17, .2, .1, .2)], 1.1)
        self.assertEqual([(t.id) for t in first], [t.id for t in tracks])
        self.assertLess(tracks[0].center, tracks[1].center)
        self.assertEqual(tracker.update([], 2), [])

    def test_stale_low_confidence_and_ambiguous_inputs(self):
        tracks = Tracker().update([(.46, .2, .08, .2), (.55, .2, .08, .2)], 1)
        c = Calibration()
        self.assertIsNone(match_face(Direction(0, .9, 10, .9), tracks, 2, c))
        self.assertIsNone(match_face(Direction(0, .05, 10, 1.5), tracks, 1.1, c))
        self.assertIsNone(match_face(Direction(3, .9, 10, 1), tracks, 1.1, c))

    def test_synthetic_audio_visual_lock_hold_and_release(self):
        tracker, speaker = Tracker(), Speaker()
        faces = [(.19, .22, .12, .22), (.44, .22, .12, .22), (.68, .22, .12, .22)]
        for t in (0, .2, .4):
            tracks = tracker.update(faces, t)
            d = Localizer().analyze(wavefront(17), timestamp=t)
            decision = speaker.update(match_face(d, tracks, t, Calibration()), tracks, t)
        self.assertEqual(decision, 3)
        self.assertEqual(speaker.update(1, tracks, .45), 3)
        self.assertEqual(speaker.update(None, tracks, .6), 3)
        self.assertIsNone(speaker.update(None, tracks, 1.6))

    def test_calibration_and_crop(self):
        calibration = Calibration.fit([(-30, .13), (-10, .37), (10, .63), (30, .87)])
        self.assertTrue(calibration.measured)
        self.assertAlmostEqual(calibration.x(0), .5, delta=.02)
        with self.assertRaises(ValueError):
            Calibration.fit([(-30, .1), (-10, .7), (10, .3), (30, .8)])
        for box in [(0, 0, .1, .1), (.9, .9, .1, .1), (.4, .4, .1, .13)]:
            x, y, w, h = crop(box, (1280, 720))
            self.assertTrue(0 <= x <= 1280-w and 0 <= y <= 720-h)
            self.assertAlmostEqual(w/h, 16/9, delta=.01)


class TrialTests(unittest.TestCase):
    def test_pcm_manifest_and_circular_error(self):
        self.assertEqual(circular_error(-179, 179), 2)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            wave = wavefront(-30)
            wavfile.write(root / "sample.wav", 48000, (wave*32768).astype(np.int16))
            (root / "manifest.csv").write_text("angle_deg,wav,distance_m\n-30,sample.wav,1.5\n")
            score = angle_trials(root / "manifest.csv", Localizer())
            self.assertEqual(score["labelled_trials"], 1)
            self.assertLessEqual(score["median_error_deg"], 4)
            self.assertFalse(score["coverage_met"])

    def test_speaker_scoring_tracks_wrong_cut_and_no_lock(self):
        events = [{"event": "truth", "time": 1., "id": 2},
                  {"event": "frame", "time": 1.1, "target": 1, "mode": "auto"},
                  {"event": "frame", "time": 1.3, "target": 1, "mode": "auto"},
                  {"event": "frame", "time": 1.5, "target": 2, "mode": "auto"},
                  {"event": "truth", "time": 2., "id": 3},
                  {"event": "frame", "time": 2.3, "target": 3, "mode": "manual"}]
        score = speaker_trials(events)
        self.assertEqual(score["lock_rate"], .5)
        self.assertEqual(score["first_lock_p95_s"], .5)
        self.assertEqual(score["wrong_switches"], 1)


if __name__ == '__main__':
    unittest.main()
