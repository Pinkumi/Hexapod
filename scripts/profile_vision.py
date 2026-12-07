#!/usr/bin/env python3
"""Mide por separado captura, codificación JPEG, detección de personas, manos y la carga combinada.

No necesita el servidor ni toca servos. Abre la cámara CSI directamente (falla si
otro proceso la tiene abierta; usa --synthetic para medir sin cámara). Guarda solo
métricas en artifacts/vision-profile.json, nunca imágenes.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

import cv2  # noqa: E402
import numpy as np  # noqa: E402


def stats(values):
    if not values:
        return None
    ordered = sorted(values)
    return dict(n=len(values), mean=round(statistics.mean(values), 2), p50=round(ordered[len(ordered) // 2], 2),
                p90=round(ordered[int(len(ordered) * .9) - 1], 2), max=round(max(values), 2))


def temperature():
    try:
        return float(Path('/sys/class/thermal/thermal_zone0/temp').read_text()) / 1000
    except (OSError, ValueError):
        return None


class Source:
    def __init__(self, synthetic, width=640, height=480):
        self.camera = None
        self.frame = np.random.default_rng(1).integers(0, 255, (height, width, 3), np.uint8)
        if not synthetic:
            from picamera2 import Picamera2
            self.camera = Picamera2()
            self.camera.configure(self.camera.create_video_configuration(main={'size': (width, height), 'format': 'RGB888'}, buffer_count=4))
            self.camera.start()

    def capture(self):
        return self.camera.capture_array() if self.camera else self.frame.copy()

    def close(self):
        if self.camera:
            self.camera.stop()
            self.camera.close()


def profile_capture(source, seconds):
    times, frames, begin = [], [], time.perf_counter()
    while time.perf_counter() - begin < seconds:
        t = time.perf_counter()
        frame = source.capture()
        times.append((time.perf_counter() - t) * 1000)
        frames.append(frame)
        frames = frames[-1:]
    return dict(capture_ms=stats(times), fps=round(len(times) / seconds, 2)), frames[-1]


def profile_jpeg(frame, n=60, quality=75):
    times, sizes = [], []
    for _ in range(n):
        t = time.perf_counter()
        ok, data = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
        times.append((time.perf_counter() - t) * 1000)
        sizes.append(len(data))
    return dict(encode_ms=stats(times), bytes=int(statistics.mean(sizes)),
                mbit_s_at_30fps=round(statistics.mean(sizes) * 8 * 30 / 1e6, 2))


def profile_detection(frame, threads, n=40):
    from app.vision.yolox import YoloXDetector
    detector = YoloXDetector(ROOT / 'models/yolox_nano.onnx', threads=threads)
    detector.detect(frame)  # calentamiento
    total, people = [], 0
    for _ in range(n):
        detections, elapsed = detector.detect(frame, confidence=.35, classes=['person'])
        total.append(elapsed)
        people = max(people, len(detections))
    return dict(threads=threads, detect_ms=stats(total), max_fps_single=round(1000 / statistics.mean(total), 2), people=people)


def profile_hands(frame, n=40):
    from app.vision.hand_model import HandModel
    model = HandModel(ROOT / 'models/hand_landmarker.task')
    model.detect(frame)
    times, found = [], 0
    for _ in range(n):
        t = time.perf_counter()
        found = max(found, len(model.detect(frame)))
        times.append((time.perf_counter() - t) * 1000)
    model.close()
    return dict(hands_ms=stats(times), hands_found=found)


def profile_combined(source, seconds, threads, hands, stream_fps, detect_rate):
    """Captura + JPEG (como el streaming) + detección + manos en hilos, como en el servidor."""
    from app.vision.yolox import YoloXDetector
    detector = YoloXDetector(ROOT / 'models/yolox_nano.onnx', threads=threads)
    hand_model = None
    if hands:
        from app.vision.hand_model import HandModel
        hand_model = HandModel(ROOT / 'models/hand_landmarker.task')
    latest = {'frame': source.capture(), 'id': 0, 'time': time.monotonic()}
    lock, stop = threading.Lock(), threading.Event()
    marks = {'capture': [], 'jpeg': [], 'detect': [], 'hands': []}
    latency, ages = [], []

    def capture():
        last_jpeg = 0
        while not stop.is_set():
            frame = source.capture()
            now = time.monotonic()
            with lock:
                latest.update(frame=frame, id=latest['id'] + 1, time=now)
            marks['capture'].append(now)
            if now - last_jpeg >= 1 / stream_fps:
                cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
                marks['jpeg'].append(time.monotonic())
                last_jpeg = now
            if not source.camera:
                time.sleep(1 / 30)

    def detect():
        while not stop.is_set():
            begin = time.monotonic()
            with lock:
                frame, captured = latest['frame'], latest['time']
            _, elapsed = detector.detect(frame, confidence=.35, classes=['person'])
            done = time.monotonic()
            latency.append(elapsed)
            ages.append((done - captured) * 1000)
            marks['detect'].append(done)
            if detect_rate:
                stop.wait(max(0, 1 / detect_rate - (time.monotonic() - begin)))

    def hand_loop():
        while not stop.is_set():
            begin = time.monotonic()
            with lock:
                frame = latest['frame']
            hand_model.detect(frame)
            marks['hands'].append(time.monotonic())
            stop.wait(max(0, .2 - (time.monotonic() - begin)))

    import psutil
    psutil.cpu_percent()
    workers = [threading.Thread(target=capture), threading.Thread(target=detect)]
    if hand_model:
        workers.append(threading.Thread(target=hand_loop))
    for w in workers:
        w.start()
    cpu, temps = [], []
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(1)
        cpu.append(psutil.cpu_percent())
        temps.append(temperature())
    stop.set()
    for w in workers:
        w.join(5)
    rate = lambda m: round(len(m) / seconds, 2)
    return dict(threads=threads, hands=hands, stream_fps_cap=stream_fps, detect_rate_cap=detect_rate,
                capture_fps=rate(marks['capture']), jpeg_fps=rate(marks['jpeg']), detect_fps=rate(marks['detect']),
                hands_fps=rate(marks['hands']), detect_ms=stats(latency), result_age_ms=stats(ages),
                cpu_percent=stats(cpu), temperature_c=max([t for t in temps if t is not None], default=None))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=float, default=15)
    parser.add_argument('--synthetic', action='store_true')
    args = parser.parse_args()
    report = dict(started=time.strftime('%Y-%m-%d %H:%M:%S'), temperature_start_c=temperature(), synthetic=args.synthetic)
    source = Source(args.synthetic)
    try:
        report['capture'], frame = profile_capture(source, 5)
        print('captura', report['capture'], flush=True)
        report['jpeg'] = profile_jpeg(frame)
        print('jpeg', report['jpeg'], flush=True)
        report['detection'] = [profile_detection(frame, t) for t in (2, 3, 4)]
        for row in report['detection']:
            print('deteccion', row, flush=True)
        report['hands'] = profile_hands(frame)
        print('manos', report['hands'], flush=True)
        report['combined'] = []
        for threads, hands, stream, rate in ((2, False, 30, 0), (2, True, 30, 0), (3, False, 30, 0),
                                             (3, True, 30, 0), (3, True, 15, 0), (4, True, 15, 0), (3, True, 15, 6)):
            row = profile_combined(source, args.seconds, threads, hands, stream, rate)
            report['combined'].append(row)
            print('combinado', json.dumps(row), flush=True)
    finally:
        source.close()
        report['temperature_end_c'] = temperature()
        (ROOT / 'artifacts').mkdir(exist_ok=True)
        (ROOT / 'artifacts/vision-profile.json').write_text(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
