#!/usr/bin/env python3
"""Seguimiento en SIMULACIÓN con la cámara CSI real. No abre I²C ni mueve servos.

Usa los mismos servicios que el servidor (cámara, YOLOX en perfil SEGUIMIENTO y,
opcionalmente, manos) y un controlador simulado con configuración temporal.
Registra FPS sostenido, antigüedad de la detección, personas y estado; guarda
métricas en artifacts/follow-sim-camera.json, nunca imágenes.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=float, default=45)
    parser.add_argument('--hands', action='store_true')
    args = parser.parse_args()
    from app.camera import CameraService
    from app.vision.worker import VisionService
    from app.vision.hands import HandService
    from app.motion.config import ConfigStore
    from app.motion.controller import MotionController

    camera = CameraService()
    if not camera.start()['available']:
        raise SystemExit(f'Cámara no disponible: {camera.status()["error"]}')
    vision, hands = VisionService(camera), HandService(camera)
    vision.configure(profile='SEGUIMIENTO', confidence=.35, classes=['person'])
    vision.start()
    if args.hands:
        hands.start()
    robot = MotionController(ConfigStore(Path(tempfile.mkdtemp()) / 'motion.json'))
    assert robot.mode_name == 'SIMULACION' and robot.physical_factory is None
    robot.vision_source, robot.hand_source = vision.status, (hands.status if args.hands else None)
    robot.start()
    samples, started = [], time.monotonic()
    try:
        with robot.lock:
            token = robot.claim()
        time.sleep(1.5)
        with robot.lock:
            robot.arm(robot.claim(token))
            robot.posture, robot.feet = 'DE_PIE', robot.planner.neutral(0)
            robot.angles = robot.kin.inverse(robot.feet)
        while time.monotonic() - started < args.seconds:
            v = vision.status()
            with robot.lock:
                token = robot.claim(token)
                if not robot.follow.active and robot.state == robot.State.INACTIVO and v['people_count']:
                    try:
                        robot.follow_start(token, v)
                    except ValueError as exc:
                        robot.log(f'No inicia: {exc}')
                snap = robot.snapshot()
            h = hands.status() if args.hands else {}
            samples.append(dict(t=round(time.monotonic() - started, 1), fps=v['fps_sustained'], age=v['age_seconds'],
                                people=v['people_count'], stages=v['stages_ms'], hands_fps=h.get('fps'),
                                temp=(v.get('metrics') or {}).get('temperature_c'), state=snap['state'],
                                follow=snap['follow'], head_pan=snap['head']['head_pan']))
            print(json.dumps(samples[-1]), flush=True)
            time.sleep(1)
    finally:
        robot.close()
        hands.stop()
        vision.stop()
        camera.stop()
    fps = [s['fps'] for s in samples if s['fps']]
    report = dict(seconds=args.seconds, hands=args.hands, samples=samples,
                  fps_min=min(fps, default=None), fps_mean=round(sum(fps) / len(fps), 2) if fps else None,
                  people_seen=any(s['people'] for s in samples), events=snap['events'])
    (ROOT / 'artifacts').mkdir(exist_ok=True)
    (ROOT / 'artifacts/follow-sim-camera.json').write_text(json.dumps(report, indent=2))
    print('RESUMEN', json.dumps({k: v for k, v in report.items() if k not in ('samples',)}), flush=True)


if __name__ == '__main__':
    main()
