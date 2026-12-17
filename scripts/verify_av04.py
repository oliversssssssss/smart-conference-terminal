"""Offline three-seat sequence. No device access. Uses the held-out LibriSpeech split."""
import json
from time import perf_counter

import numpy as np

from conference.av04 import Array, Front, ROOT
from conference.core import Track
from conference.focus import Screen
from conference.runtime import Presentation, Video, Audio, percentiles
from train_av04 import propagate
from train_room_speech_gate import read_audio, cached_items, selection, CACHE


def main():
    loc = Front(Array.load())
    items = cached_items("test", ROOT/"artifacts/datasets/librispeech_subset")
    clips = [read_audio(p) for _,p in items]
    noise = [read_audio(CACHE/r["filename"]) for r in selection(CACHE) if int(r["fold"]) == 5]
    rng = np.random.default_rng(8049)
    def at(x):
        ray = np.array([(x-.5)/.68, -.13, 1.])
        return (ray/np.linalg.norm(ray))[:2]
    calibration = Screen.fit([[*at(x), x] for x in (.18,.34,.5,.66,.82)])
    presentation = Presentation(calibration)
    presentation.mode = "auto"
    frame = np.zeros((360, 640, 3), np.uint8)
    seats = [.21,.5,.79]
    rows, runtime, silence = [], [], []
    n = 0
    for k in range(30):
        target = (k%3)+1
        voice = clips[k%len(clips)]
        bg = noise[k%len(noise)]
        source = at(seats[target-1])
        snr = [5,10,20][k//3%3]
        samples = 48*2880
        def segment(y):
            start = int(rng.integers(max(1,len(y)-samples)))
            data = np.resize(y[start:start+samples], samples)
            return data/(np.std(data)+1e-9)
        src, background = segment(voice), segment(bg)
        locks = []
        accepted = 0
        for i in range(48):
            t = n*.06
            n += 1
            audio = np.zeros((2048,8))
            if i < 40:
                sl = slice(i*2880,i*2880+2048)
                direct = propagate(src[sl], loc.positions, source, 1.35, 342.)
                reflect = propagate(np.roll(src[sl], 368), loc.positions, [-.45,.52], 3., 342.)
                room = propagate(background[sl], loc.positions, [.51,.34], 2., 342.)
                audio[:,:6] = .012*(direct+.22*reflect+10**(-snr/20)*room+rng.normal(0,.04,direct.shape))
            pcm = np.clip(audio*32768,-32768,32767).astype(np.int16)
            start = perf_counter()
            d = loc.analyze(pcm,t)
            runtime.append(1000*(perf_counter()-start))
            accepted += d.uv is not None
            tracks = tuple(Track(j+1,(x-.055,.3,.11,.18),t) for j,x in enumerate(seats))
            presentation.update(Video(frame,tracks,t,30), Audio(d,pcm))
            locks.append(presentation.target)
        correct = [i*.06 for i,c in enumerate(locks[:40]) if c==target]
        wrong = sum(c is not None and c!=target and c!=old for old,c in zip(locks,locks[1:]))
        rows.append(dict(turn=k+1, target=target, snr=snr, accepted=accepted,
                         first_lock_s=correct[0] if correct else None, correct_windows=len(correct),
                         wrong_switches=wrong))
    for i in range(40):
        t = (n+i)*.06
        tracks = tuple(Track(j+1,(x-.055,.3,.11,.18),t) for j,x in enumerate(seats))
        pcm = np.zeros((2048,8), dtype=np.int16)
        presentation.update(Video(frame,tracks,t,30), Audio(loc.analyze(pcm,t),pcm))
        silence.append(presentation.target)
    locks = [r["first_lock_s"] for r in rows if r["first_lock_s"] is not None]
    stats = dict(description="Simulated propagation, virtual face boxes and ideal screen fit, held-out corpus reused",
                 turns=len(rows), locked=len(locks), wrong_switches=sum(r["wrong_switches"] for r in rows),
                 first_lock_s=percentiles(locks), released_in_silence=not any(silence[-10:]),
                 audio_ms=percentiles(runtime))
    print(json.dumps(stats,indent=2))
    out = ROOT/"results/av04/sequence.json"
    out.parent.mkdir(exist_ok=True, parents=True)
    out.write_text(json.dumps(dict(stats=stats, trials=rows), indent=2)+"\n", encoding="utf8")


if __name__ == "__main__":
    main()
