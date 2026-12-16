import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from conference.core import Calibration, Direction, Track
from conference.devices import AudioBuffer, Input, select_camera, select_input
from conference.runtime import Audio, Engine, Presentation, Video, load_calibration, save_calibration
from conference.analysis import direction_row, pcm_statistics


class DeviceTests(unittest.TestCase):
    def test_audio_only_mode_has_no_camera_dependency(self):
        engine = Engine(None, video_enabled=False)
        with patch.object(engine, "_audio_loop") as audio, patch.object(engine, "_video_loop") as video:
            engine.start()
            self.assertTrue(engine.join())
        audio.assert_called_once()
        video.assert_not_called()
        self.assertEqual(engine.metrics()["active_channels"], list(range(6)))
        self.assertEqual(engine.video_state, "未启用")

    def test_pcm_report_handles_silent_constant_and_duplicated_channels(self):
        pcm = np.zeros((2048, 8), dtype=np.int16)
        pcm[:, 0] = pcm[:, 1] = np.arange(2048) - 1024
        pcm[:, 2] = 500
        report = pcm_statistics(pcm)
        self.assertEqual(report["correlation"][0][1], 1.)
        self.assertIsNone(report["correlation"][2][0])
        self.assertEqual(report["ac_rms"][2], 0.)
        self.assertIn([0, 1], report["identical_channel_pairs"])
        self.assertTrue(report["all_zero"][3])
        json.dumps(report, allow_nan=False)
        self.assertIsNone(direction_row(Direction(None, 0, 0, 1), .1)["angle_deg"])

    def test_selects_raw_hardware_even_with_a_shared_api_and_similar_name(self):
        devices = [Input(1, "MicArray", "Windows WASAPI", 8),
                   Input(2, "Realtek Mic Array", "Windows WDM-KS", 2),
                   Input(3, "Microphone (MicArray)", "Windows WDM-KS", 8)]
        self.assertEqual(select_input(devices, "Windows WDM-KS", "micarray").index, 3)
        with self.assertRaises(RuntimeError):
            select_input(devices, "Windows WDM-KS", "micarray", 1)
        with self.assertRaises(RuntimeError):
            select_input(devices + [Input(4, "MicArray", "Windows WDM-KS", 8)], "Windows WDM-KS", "micarray")
        self.assertEqual(select_camera([(0, "Webcam"), (3, "USB Camera")]), 3)
        with self.assertRaises(RuntimeError):
            select_camera([(0, "Webcam")])

    def test_audio_buffer_keeps_latest_packets_and_copies_callback_memory(self):
        buffer = AudioBuffer(size=2)
        samples = np.ones((960, 8), dtype=np.int16)
        clock = SimpleNamespace(inputBufferAdcTime=91.98, currentTime=92.)
        for i in range(5):
            buffer.callback(samples * i, 960, clock, i == 1)
        buffer.callback(samples, 960, clock, False)
        samples[:] = -1
        first, latest = buffer.queue.get(), buffer.queue.get()
        self.assertEqual((buffer.blocks, buffer.dropped, buffer.xruns), (6, 4, 1))
        self.assertEqual((first[0], latest[0], latest[2][0, 0]), (5, 6, 1))

    def test_failed_workers_stop_gracefully_and_report_different_errors(self):
        engine = Engine(0)
        with (patch("conference.runtime.audio_device", side_effect=RuntimeError("mic removed")),
              patch("conference.runtime.open_camera", side_effect=RuntimeError("camera removed")),
              self.assertLogs(level="ERROR") as logs):
            engine.start()
            self.assertTrue(engine.join())
        self.assertEqual(engine.audio_state, "mic removed")
        self.assertEqual(engine.video_state, "camera removed")
        self.assertEqual(len(logs.records), 2)


class PresentationTests(unittest.TestCase):
    def test_operator_modes_and_timestamp_gate(self):
        app = Presentation()
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        for i in range(12):
            now = .1*i
            faces = (Track(4, (.44, .2, .12, .19), now),)
            audio = Audio(Direction(0, .95, 10, now), np.zeros((2048, 8)))
            app.mode = "auto"
            self.assertEqual(app.update(Video(frame, faces, now, 30), audio), (0, 0, 640, 360))
        app.allow_provisional = True
        for i in range(12, 22):
            now = .1*i
            faces = (Track(4, (.44, .2, .12, .19), now),)
            stale = Audio(Direction(0, .95, 10, now-.8), np.zeros((2048, 8)))
            app.update(Video(frame, faces, now, 30), stale)
            self.assertIsNone(app.target)
        app.mode, app.manual_id = "manual", 4
        box = app.update(Video(frame, faces, 2.2, 30), None)
        self.assertLess(box[2], 640)
        app.update(Video(frame, (), 4, 30), None)
        self.assertEqual(app.coordinates, (0, 0, 640, 360))

    def test_calibration_survives_restart_and_checks_rotation(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "calibration.json"
            self.assertEqual(load_calibration(path), Calibration())
            model = save_calibration(path, [(-35, .15), (-8, .4), (12, .65), (30, .9)])
            self.assertEqual(load_calibration(path), model)
            self.assertFalse(load_calibration(path, rotation=False).measured)
            with self.assertRaises(ValueError):
                save_calibration(path, [(0, .5)])
            self.assertEqual(len(json.loads(path.read_text())["samples"]), 4)


if __name__ == "__main__":
    unittest.main()
