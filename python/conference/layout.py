"""Render a clean 720p programme and map overlay coordinates to its wide pane."""
import cv2
import numpy as np


def dual_view(frame, track):
    out = np.full((720, 1280, 3), (24, 18, 14), dtype=np.uint8)
    height, width = frame.shape[:2]
    ratio = min(864/width, 720/height)
    w, h = round(width*ratio), round(height*ratio)
    left, top = (864-w)//2, (720-h)//2
    out[top:top+h, left:left+w] = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)
    pane = out[top:top+h, 872:]
    if track is None:
        pane[:] = (42, 34, 28)
        for i, half in enumerate((9, 17, 27, 17, 9)):
            cx = 180+i*12
            cv2.line(pane, (cx,h//2-half), (cx,h//2+half), (117,102,86), 5, cv2.LINE_AA)
    else:
        # Tracker already smooths each face. Cut directly between IDs so the
        # close-up never passes through the people sitting between speakers.
        x, y, bw, bh = track.box
        aspect = pane.shape[1]/h
        ch = min(height, width/aspect, max(.30*height, 2.35*bh*height, 1.65*bw*width/aspect))
        cw = max(1, round(ch*aspect))
        ch = max(1, round(ch))
        a = min(max(0, round((x+bw/2)*width-cw/2)), width-cw)
        b = min(max(0, round((y+bh/2)*height-.42*ch)), height-ch)
        pane[:] = cv2.resize(frame[b:b+ch,a:a+cw], (pane.shape[1],h))
    return out, (left, top, w, h)
