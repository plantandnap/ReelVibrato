#!/usr/bin/env python3
"""Drives Tests/engine_test and checks the vibrato engine against its specification.
Usage: python3 analyse_engine.py /path/to/engine_test"""
import subprocess, sys, tempfile, os
import numpy as np
from scipy.signal import hilbert

EXE = sys.argv[1] if len(sys.argv) > 1 else "./engine_test"
SR = 48000
F0 = 440.0
fails = []

def run(seconds, rate, depth, mode="active", sr=SR):
    with tempfile.NamedTemporaryFile(suffix=".f32", delete=False) as t:
        path = t.name
    out = subprocess.run([EXE, str(sr), str(seconds), str(rate), str(depth), mode, path],
                         capture_output=True, text=True, check=True).stdout
    latency = int(out.split()[1])
    y = np.fromfile(path, dtype=np.float32).astype(np.float64)
    os.unlink(path)
    n = np.arange(len(y))
    x = 0.5 * np.sin(2 * np.pi * F0 * n / sr)
    return x, y, latency

def inst_cents(y, sr=SR):
    ph = np.unwrap(np.angle(hilbert(y)))
    f = np.diff(ph) * sr / (2 * np.pi)
    return 1200 * np.log2(np.maximum(f, 1e-3) / F0)

def check(name, ok, detail):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    if not ok: fails.append(name)

def vib_test(rate, depth, seconds, expected_cents, tol_cents, sr=SR):
    x, y, lat = run(seconds, rate, depth, sr=sr)
    c = inst_cents(y, sr)
    skip = int(0.4 * sr)            # drop edge / Hilbert transients
    c = c[skip:-skip]
    c = c - np.median(c)            # remove tiny offset
    pos, neg = np.percentile(c, 99.8), np.percentile(c, 0.2)
    peak = 0.5 * (pos - neg)
    # modulation frequency from the pitch curve
    spec = np.abs(np.fft.rfft((c - c.mean()) * np.hanning(len(c))))
    freqs = np.fft.rfftfreq(len(c), 1 / sr)
    fmod = freqs[np.argmax(spec[1:]) + 1]
    rms_in, rms_out = np.sqrt(np.mean(x[skip:-skip] ** 2)), np.sqrt(np.mean(y[skip:-skip] ** 2))
    check(f"rate={rate} depth={depth}: peak deviation",
          abs(peak - expected_cents) <= tol_cents,
          f"measured +/-{peak:.1f} cents (expected ~{expected_cents:.1f}), +{pos:.1f}/{neg:.1f}")
    fres = 1 / (len(c) / sr)
    check(f"rate={rate} depth={depth}: LFO frequency",
          abs(fmod - rate) <= max(0.05 * rate, 1.5 * fres),
          f"measured {fmod:.3f} Hz (expected {rate} Hz)")
    check(f"rate={rate} depth={depth}: level preserved",
          abs(20 * np.log10(rms_out / rms_in)) < 0.2,
          f"{20*np.log10(rms_out/rms_in):+.3f} dB")

print("== pitch modulation ==")
vib_test(5.0, 0.5, 6, 50, 3)
vib_test(5.0, 1.0, 6, 100, 5)
vib_test(25.0, 1.0, 4, 100, 6)
vib_test(1.0, 1.0, 10, 100, 5)
vib_test(0.1, 1.0, 40, 32.6, 3)       # slow: sweep amplitude is capped at 30 ms
vib_test(12.0, 0.1, 6, 10, 1.5)
vib_test(5.0, 1.0, 6, 100, 5, sr=44100)
vib_test(5.0, 1.0, 6, 100, 5, sr=96000)

print("== zero depth / bypass are an exact delay (time-aligned) ==")
for label, args in (("depth=0", (3, 5.0, 0.0, "active")), ("bypassed", (3, 5.0, 1.0, "bypass"))):
    x, y, lat = run(*args)
    ref = np.concatenate([np.zeros(lat), x[:-lat]])
    err = np.max(np.abs(y[lat + 10:] - ref[lat + 10:]))
    check(f"{label}: output == input delayed by {lat} samples", err < 1e-6, f"max error {err:.2e}")

print("== bypass toggling is click-free ==")
x, y, lat = run(4, 5.0, 1.0, "toggle")
d_in = np.max(np.abs(np.diff(x)))
d_out = np.max(np.abs(np.diff(y[lat:])))
check("max sample-to-sample step", d_out < 1.5 * d_in + 0.01, f"{d_out:.4f} (clean sine step {d_in:.4f})")
check("no overs", np.max(np.abs(y)) < 0.52, f"peak {np.max(np.abs(y)):.4f}")

print()
print("ALL PASSED" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
