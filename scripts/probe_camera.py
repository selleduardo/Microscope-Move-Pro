#!/usr/bin/env python3
"""
Find out which resolutions the microscope camera really delivers.

Read-only probe: it opens the camera with OpenCV, asks for a list of common
resolutions and, for each one, reads real frames and reports the size that
actually came back (OpenCV silently keeps the previous mode or snaps to the
nearest one when a request is not supported, so the reported width/height
alone cannot be trusted). The Corvus is not touched. Run it with the
microscope program closed, because only one program can own the camera.

Usage (from the repository root, Python of the lab PC):
    python scripts/probe_camera.py
    python scripts/probe_camera.py --index 1 --backend dshow --out camera_probe.txt
    python scripts/probe_camera.py --save-frames probe_frames

Options:
    --index N          OpenCV camera index (same as [camera] index in config.ini).
    --backend NAME     auto, dshow, msmf, v4l2 or all (default: all that exist here).
    --out FILE         also write the report to FILE.
    --save-frames DIR  save one PNG per distinct delivered size. Point the camera at
                       the same micrometer slide for all of them: if a smaller mode
                       shows the same field of view it is scaled or binned; if it
                       shows only the centre it is a crop (ROI), and the width/1280
                       scaling of the calibration would be wrong for it.

What the report means:
  * "delivered" is the shape of a frame returned by read(); it is the truth.
  * The largest delivered size is the camera's largest mode as seen through that
    backend/driver. It is the sensor's native size only if the datasheet agrees
    and the image is sharp at 1:1 (an interpolated mode looks soft).
  * "grey image" = the three colour channels are practically identical, which is
    what a monochrome camera (e.g. a DMK) looks like through OpenCV.
"""

import argparse
import sys
import time
from pathlib import Path

import cv2
import numpy as np

CANDIDATES = [
    (160, 120), (320, 240), (640, 480), (800, 600), (1024, 768),
    (1280, 720), (1280, 960), (1280, 1024), (1600, 1200), (1920, 1080),
    (2048, 1536), (2448, 2048), (2592, 1944), (3264, 2448), (3840, 2160),
]

BACKENDS = {
    "auto": getattr(cv2, "CAP_ANY", 0),
    "dshow": getattr(cv2, "CAP_DSHOW", None),
    "msmf": getattr(cv2, "CAP_MSMF", None),
    "v4l2": getattr(cv2, "CAP_V4L2", None),
}

lines = []


def say(text=""):
    print(text)
    lines.append(text)


def fourcc_text(value):
    code = int(value)
    if code <= 0:
        return "n/a"
    text = "".join(chr((code >> (8 * i)) & 0xFF) for i in range(4))
    return text if text.isprintable() else f"0x{code:08X}"


def read_frame(cam, discard=2):
    """Read a few frames and return the last good one (the first ones are often stale)."""
    frame = None
    for _ in range(discard + 1):
        ok, f = cam.read()
        if ok and f is not None:
            frame = f
    return frame


def is_grey(frame):
    if frame is None or frame.ndim != 3 or frame.shape[2] < 3:
        return frame is not None and frame.ndim == 2
    f = frame.astype(np.int16)
    return int(np.abs(f[..., 0] - f[..., 1]).max()) <= 3 and int(np.abs(f[..., 1] - f[..., 2]).max()) <= 3


def measure_fps(cam, n=15):
    start = time.time()
    got = 0
    for _ in range(n):
        ok, _ = cam.read()
        got += bool(ok)
    elapsed = time.time() - start
    return got / elapsed if elapsed > 0 and got else 0.0


def probe(index, name, api, save_dir):
    say(f"=== backend: {name} ===")
    cam = cv2.VideoCapture(index) if api == BACKENDS["auto"] else cv2.VideoCapture(index, api)
    if not cam.isOpened():
        say(f"  could not open camera index {index} with this backend")
        cam.release()
        return None

    try:
        backend_name = cam.getBackendName()
    except Exception:
        backend_name = "?"
    first = read_frame(cam)
    w0 = int(cam.get(cv2.CAP_PROP_FRAME_WIDTH))
    h0 = int(cam.get(cv2.CAP_PROP_FRAME_HEIGHT))
    say(f"  OpenCV backend in use: {backend_name}")
    say(f"  default mode reported: {w0} x {h0}, {cam.get(cv2.CAP_PROP_FPS):.1f} fps, "
        f"fourcc {fourcc_text(cam.get(cv2.CAP_PROP_FOURCC))}")
    if first is None:
        say("  no frame could be read in the default mode")
        cam.release()
        return None
    say(f"  default mode delivered: {first.shape[1]} x {first.shape[0]} px, dtype {first.dtype}, "
        f"{'grey image (monochrome camera?)' if is_grey(first) else 'colour image'}")

    delivered = {}
    for w, h in CANDIDATES:
        cam.set(cv2.CAP_PROP_FRAME_WIDTH, w)
        cam.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
        frame = read_frame(cam)
        rep = (int(cam.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cam.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        if frame is None:
            say(f"  asked {w:>4} x {h:<4} -> no frame (reported {rep[0]} x {rep[1]})")
            continue
        got = (frame.shape[1], frame.shape[0])
        status = "exact" if got == (w, h) else "NOT granted"
        say(f"  asked {w:>4} x {h:<4} -> delivered {got[0]:>4} x {got[1]:<4} ({status}; reported {rep[0]} x {rep[1]})")
        if got not in delivered:
            delivered[got] = (frame.copy(), measure_fps(cam))

    # Put the camera back in the mode it had when we started.
    cam.set(cv2.CAP_PROP_FRAME_WIDTH, w0)
    cam.set(cv2.CAP_PROP_FRAME_HEIGHT, h0)
    cam.release()

    say("  distinct sizes delivered (measured fps is approximate):")
    for (w, h), (frame, fps) in sorted(delivered.items()):
        say(f"    {w} x {h}   ~{fps:.1f} fps   {w * h / 1e6:.2f} Mpx")
        if save_dir is not None:
            save_dir.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(save_dir / f"{name}_{w}x{h}.png"), frame)
    if delivered:
        w, h = max(delivered, key=lambda s: s[0] * s[1])
        say(f"  largest size delivered: {w} x {h} ({w * h / 1e6:.2f} Mpx)")
    return delivered


def main():
    parser = argparse.ArgumentParser(description="Probe the resolutions a camera really delivers.")
    parser.add_argument("--index", type=int, default=0)
    parser.add_argument("--backend", default="all", choices=["all", "auto", "dshow", "msmf", "v4l2"])
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--save-frames", type=Path, default=None, metavar="DIR")
    args = parser.parse_args()

    say(f"OpenCV {cv2.__version__}, Python {sys.version.split()[0]}, platform {sys.platform}")
    say(f"Camera index {args.index}. Close the microscope program before running this.")
    say()

    names = list(BACKENDS) if args.backend == "all" else [args.backend]
    any_ok = False
    for name in names:
        api = BACKENDS[name]
        if api is None:
            continue
        if probe(args.index, name, api, args.save_frames) is not None:
            any_ok = True
        say()

    if not any_ok:
        say("No backend could read a frame. Check the cable, the driver, that no other program "
            "is using the camera, and the index (a built-in webcam may take index 0).")
    say("Write the model, the serial number and these results in docs/TESTES_LABORATORIO.md (L0).")

    if args.out is not None:
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nReport written to {args.out}")
    return 0 if any_ok else 1


if __name__ == "__main__":
    sys.exit(main())
