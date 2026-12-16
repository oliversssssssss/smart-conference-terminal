import os
import unittest

import numpy as np

from conference.core import Localizer
from conference.native import NativeSRP
from test_conference import wavefront


class NativeTests(unittest.TestCase):
    def test_requested_library_must_exist(self):
        with self.assertRaises(OSError):
            NativeSRP("absent-conference-library")

    @unittest.skipUnless(os.getenv("EE401_SRP_LIB"), "requires the compiled C++17 library")
    def test_equivalence_on_masked_geometry_and_signed_angles(self):
        native = NativeSRP(os.environ["EE401_SRP_LIB"])
        python_locator = Localizer()
        native_locator = Localizer(native=native)
        for dead in (True, False):
            for angle in range(-180, 180, 15):
                for snr in (0, 15):
                    with self.subTest(angle=angle, snr=snr, dead=dead):
                        pcm = wavefront(angle, snr, seed=angle+181, dead=dead)
                        pure = python_locator.analyze(pcm, timestamp=0.)
                        compiled = native_locator.analyze(pcm, timestamp=0.)
                        self.assertEqual(pure.angle, compiled.angle)
                        self.assertEqual(pure.pairs, compiled.pairs)
                        np.testing.assert_allclose(pure.confidence, compiled.confidence, atol=1e-9)
