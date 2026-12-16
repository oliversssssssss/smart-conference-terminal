"""Enumerate PortAudio inputs and record only a verified MicArray 8-channel input."""
import argparse
import json
import time
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'results' / 'audio'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--record', action='store_true')
    parser.add_argument('--api', help='restrict MicArray capture to an exact PortAudio host API name')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    log = []
    log_path = OUT / 'audio_devices.txt'
    if log_path.exists():
        log_path = OUT / f'audio_devices_{time.strftime("%Y%m%d_%H%M%S")}.txt'
    def note(message):
        print(message, flush=True)
        log.append(str(message))
        log_path.write_text('\n'.join(log) + '\n', encoding='utf-8')

    apis = sd.query_hostapis()
    devices = sd.query_devices()
    note('PortAudio host APIs: ' + json.dumps(apis, ensure_ascii=False, default=list))
    candidates = []
    for i, d in enumerate(devices):
        if d['max_input_channels']:
            note(f"index={i} api={apis[d['hostapi']]['name']} name={d['name']} max_input={d['max_input_channels']} default_rate={d['default_samplerate']}")
            if 'micarray' in d['name'].lower() and (not args.api or apis[d['hostapi']]['name'] == args.api):
                candidates.append((i, d))
    if not candidates:
        note('BLOCKED: no MicArray input endpoint is exposed by PortAudio.')
        return
    # Prefer WASAPI on Windows. Shared mode may convert to the endpoint's mix
    # format, so this test does not itself prove a bit-perfect hardware path.
    candidates.sort(key=lambda item: 0 if apis[item[1]['hostapi']]['name'] == 'Windows WASAPI' else 1)
    for index, dev in candidates:
        for exclusive in (False, True) if 'WASAPI' in apis[dev['hostapi']]['name'] else (False,):
            try:
                settings = sd.WasapiSettings(exclusive=exclusive) if 'WASAPI' in apis[dev['hostapi']]['name'] else None
                sd.check_input_settings(device=index, channels=8, dtype='int16', samplerate=48000, extra_settings=settings)
                note(f"FORMAT SUPPORTED: device={index} api={apis[dev['hostapi']]['name']} exclusive={exclusive}; 48000 Hz 8ch int16")
            except Exception as exc:
                note(f'FORMAT NOT SUPPORTED: device={index}, exclusive={exclusive}: {exc!r}')
                continue
            if not args.record:
                continue
            target = OUT / 'raw_8ch_48k.wav'
            if target.exists():
                target = OUT / f'raw_8ch_48k_{time.strftime("%Y%m%d_%H%M%S")}.wav'
            try:
                captured = sd.rec(480000, samplerate=48000, channels=8, dtype='int16', device=index, extra_settings=settings, blocking=True)
                with wave.open(str(target), 'wb') as w:
                    w.setnchannels(8); w.setsampwidth(2); w.setframerate(48000); w.writeframes(captured.tobytes())
                note(f'RECORDED: {target} shape={captured.shape}')
                analyze(captured, note, target)
                return
            except Exception as exc:
                note(f'RECORD ERROR: {exc!r}')
    if args.record:
        note('BLOCKED: no successful 8-channel capture.')
    else:
        note('Format probe only; no recording was requested.')


def analyze(data, note, recording_path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    a = data.astype(np.float64) / 32768.0
    fig, axes = plt.subplots(8, 1, figsize=(12, 12), sharex=True)
    fig2, axes2 = plt.subplots(8, 1, figsize=(12, 12), sharex=True)
    freq = np.fft.rfftfreq(len(a), 1 / 48000)
    for ch in range(8):
        v = a[:, ch]
        note(f'CH{ch}: RMS={np.sqrt(np.mean(v*v)):.8f}, peak={np.max(np.abs(v)):.8f}, all_zero={np.all(v == 0)}, clipped={np.count_nonzero((data[:, ch] == 32767) | (data[:, ch] == -32768))}')
        axes[ch].plot(np.arange(len(v))[::100] / 48000, v[::100], linewidth=.5)
        axes[ch].set_ylabel(f'CH{ch}')
        spectrum = np.abs(np.fft.rfft(v * np.hanning(len(v))))
        axes2[ch].plot(freq, 20*np.log10(np.maximum(spectrum, 1e-12)), linewidth=.5)
        axes2[ch].set_ylabel(f'CH{ch}')
    for i in range(8):
        for j in range(i + 1, 8):
            if np.array_equal(data[:, i], data[:, j]):
                note(f'IDENTICAL CHANNELS: CH{i} and CH{j}')
    correlations = np.corrcoef(a, rowvar=False)
    note('CHANNEL CORRELATION MATRIX:\n' + np.array2string(correlations, precision=6))
    note('Correlation alone does not establish whether source channels are independent.')
    suffix = recording_path.stem.removeprefix('raw_8ch_48k')
    fig.savefig(OUT / f'waveforms_8ch{suffix}.png'); fig2.savefig(OUT / f'spectrum_8ch{suffix}.png')
    plt.close('all')


if __name__ == '__main__':
    main()
