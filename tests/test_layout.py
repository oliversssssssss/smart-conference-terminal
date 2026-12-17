"""Dual panel framing and network boundaries. No device capture."""
import unittest
import numpy as np

from conference.core import Track
from conference.layout import dual_view
from conference.meeting import Room, local_ip


class LayoutTests(unittest.TestCase):
    def test_keep_panorama_fixed_while_closeup_switches(self):
        frame = np.zeros((720,1280,3),np.uint8)
        frame[:,:640] = (85,90,135)
        frame[:,640:] = (180,160,40)
        left, rect = dual_view(frame,Track(1,(.02,.2,.10,.20),1))
        right, _ = dual_view(frame,Track(2,(.86,.2,.10,.20),2))
        idle, _ = dual_view(frame,None)
        self.assertEqual(left.shape,(720,1280,3))
        self.assertEqual(rect,(0,117,864,486))
        np.testing.assert_array_equal(left[:,:864],right[:,:864])
        np.testing.assert_array_equal(left[:,:864],idle[:,:864])
        np.testing.assert_array_equal(left[300,1100],frame[100,0])
        np.testing.assert_array_equal(right[300,1100],frame[100,-1])
        self.assertFalse(np.array_equal(idle[:,872:],right[:,872:]))

    def test_full_frame_preserved_nonstandard_aspect(self):
        frame=np.full((480,640,3),125,np.uint8)
        output,(x,y,w,h)=dual_view(frame,Track(7,(.8,.75,.2,.25),0))
        self.assertAlmostEqual(w/h,4/3)
        self.assertTrue(np.all(output[y:y+h,x:x+w]==125))

    def test_lan_binding_and_fresh_invitations(self):
        for bad in ("0.0.0.0","8.8.8.8","169.254.22.9"):
            with self.assertRaises(ValueError):
                Room(bad)
        for address in ("10.1.1.2","172.16.2.3","192.168.1.10"):
            self.assertTrue(local_ip(address))
        self.assertNotEqual(Room("127.0.0.1").token, Room("127.0.0.1").token)
