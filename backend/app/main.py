"""Servidor HexaVision. Solo simulación; no controla GPIO ni servos."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from .camera import camera
from .vision.worker import PROFILES, VisionService
from .vision.hands import HandService

ROOT = Path(__file__).resolve().parents[2]

class RobotMode(StrEnum):
    DISARMED = "DISARMED"
    IDLE = "IDLE"
    MANUAL = "MANUAL"
    AUTONOMOUS = "AUTONOMOUS"
    CALIBRATION = "CALIBRATION"
    FAULT = "FAULT"
    EMERGENCY_STOP = "EMERGENCY_STOP"

class Command(BaseModel):
    direction: Literal["forward", "back", "left", "right", "turn_left", "turn_right", "stop"]
    speed: float = Field(default=0, ge=0, le=1)

class ModeRequest(BaseModel):
    mode: Literal["MANUAL", "IDLE", "AUTONOMOUS"]

class SimRobot:
    def __init__(self):
        self.mode = RobotMode.DISARMED
        self.armed = False
        self.emergency = False
        self.command = Command(direction="stop")
        self.started = datetime.now(timezone.utc)
    def state(self):
        result = {"mode": self.mode, "armed": self.armed, "emergency_stop": self.emergency,
                "command": self.command.model_dump(), "hardware": "SIMULATED",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "sensors": {"ultrasonic_cm": None, "imu": None, "battery_v": None},
                "camera": camera.status(), "vision": {"enabled": False, "fps": 0, "hardware": "INACTIVA"}}
        if "vision" in globals(): result["vision"] = vision.status()
        if "hands" in globals(): result["hands"] = hands.status()
        return result

robot = SimRobot()
vision = VisionService(camera)
hands = HandService(camera)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Arranca desarmado siempre. No se inicializa hardware real.
    robot.mode = RobotMode.DISARMED
    robot.armed = False
    yield
    await run_in_threadpool(hands.stop)
    await run_in_threadpool(vision.stop)
    await run_in_threadpool(camera.stop)

app = FastAPI(title="HexaVision", version="0.1.0", lifespan=lifespan)
app.mount('/static', StaticFiles(directory=ROOT / 'frontend'), name='static')

@app.get("/")
async def index(): return FileResponse(ROOT / "frontend/index.html")

@app.get("/api/health")
async def health(): return {"ok": True, "hardware": "SIMULATED", "mode": robot.mode}

@app.get("/api/system")
@app.get("/api/robot/state")
async def state(): return robot.state()

@app.get("/api/sensors")
async def sensors(): return robot.state()["sensors"]

@app.get("/api/camera/status")
async def camera_status(): return camera.status()

@app.post("/api/camera/start")
async def camera_start(): return await run_in_threadpool(camera.start)

@app.post("/api/camera/stop")
async def camera_stop():
    await run_in_threadpool(hands.stop)
    await run_in_threadpool(vision.stop)
    return await run_in_threadpool(camera.stop)

class CameraConfig(BaseModel):
    width: int = 640
    height: int = 480
    quality: int = Field(default=75, ge=30, le=95)
    rotation: Literal[0, 90, 180, 270] = 0

@app.post("/api/camera/settings")
async def camera_settings(req: CameraConfig):
    await run_in_threadpool(hands.stop)
    await run_in_threadpool(vision.stop)
    try: return await run_in_threadpool(camera.configure, req.width, req.height, req.quality, req.rotation)
    except ValueError as exc: raise HTTPException(422, str(exc)) from exc

@app.get("/api/vision/status")
async def vision_status(): return vision.status()

@app.get('/api/hands/status')
async def hand_status(): return hands.status()

@app.post('/api/hands/start')
async def hand_start():
    result = await run_in_threadpool(hands.start)
    if result['error'] and not result['enabled']: raise HTTPException(409, result['error'])
    return result

@app.post('/api/hands/stop')
async def hand_stop(): return await run_in_threadpool(hands.stop)

@app.get("/api/vision/classes")
async def vision_classes():
    from .vision.detector import COCO_LABELS
    return {"classes": list(COCO_LABELS), "profiles": {name: {"max_fps": rate, "input_size": size}
            for name, (rate, size) in PROFILES.items()}}

@app.post("/api/vision/start")
async def vision_start():
    result = await run_in_threadpool(vision.start)
    if result["error"] and not result["enabled"]: raise HTTPException(409, result)
    return result

@app.post("/api/vision/stop")
async def vision_stop(): return await run_in_threadpool(vision.stop)

class VisionConfig(BaseModel):
    profile: Literal["ECO", "BALANCED", "PERFORMANCE"] = "ECO"
    confidence: float = Field(default=.35, ge=.1, le=.95)
    classes: list[str] = Field(default_factory=lambda: ["person", "chair", "dining table", "bottle", "backpack", "cell phone", "tv"], max_length=80)

@app.post("/api/vision/settings")
async def vision_settings(req: VisionConfig):
    try:
        return await run_in_threadpool(vision.configure, profile=req.profile, confidence=req.confidence, classes=req.classes)
    except ValueError as exc: raise HTTPException(422, str(exc)) from exc

class PointRequest(BaseModel):
    x: float = Field(ge=0, allow_inf_nan=False)
    y: float = Field(ge=0, allow_inf_nan=False)

class TrackRequest(BaseModel):
    target_class: str
    center: PointRequest

@app.post("/api/vision/track")
async def vision_track(req: TrackRequest):
    try: return await run_in_threadpool(vision.select_target, req.target_class, req.center.model_dump())
    except ValueError as exc: raise HTTPException(409, str(exc)) from exc

@app.post("/api/vision/track/stop")
async def vision_track_stop():
    return vision.stop_tracking()

@app.get("/stream.mjpg")
async def mjpeg():
    async def frames():
        last_frame = 0
        while True:
            result = await run_in_threadpool(camera.latest, last_frame, 2.0)
            if not camera.status()["available"]: break
            if result is None:
                await asyncio.sleep(.15); continue
            last_frame, frame = result
            yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n"
    if not camera.status()["available"]: raise HTTPException(503, "Cámara apagada o no disponible")
    return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame")

@app.post("/api/robot/arm")
async def arm():
    if robot.emergency: raise HTTPException(409, "Libera la parada de emergencia antes de armar")
    robot.armed, robot.mode = True, RobotMode.IDLE
    return robot.state()

@app.post("/api/robot/disarm")
async def disarm():
    robot.command = Command(direction="stop"); robot.armed = False; robot.mode = RobotMode.DISARMED
    return robot.state()

@app.post("/api/robot/stop")
async def stop():
    robot.command = Command(direction="stop"); robot.armed = False
    robot.emergency = True; robot.mode = RobotMode.EMERGENCY_STOP
    return robot.state()

@app.post("/api/robot/reset-stop")
async def reset_stop():
    robot.emergency = False; robot.mode = RobotMode.DISARMED; robot.armed = False
    return robot.state()

@app.post("/api/robot/mode")
async def set_mode(req: ModeRequest):
    if req.mode != "IDLE" and not robot.armed: raise HTTPException(409, "Sistema desarmado")
    robot.command = Command(direction="stop") # cancela marcha previa al cambiar de modo
    robot.mode = RobotMode(req.mode)
    return robot.state()

@app.post("/api/robot/command")
async def command(req: Command):
    if robot.emergency or not robot.armed or robot.mode != RobotMode.MANUAL:
        raise HTTPException(409, "Comando rechazado: requiere armado y modo MANUAL")
    robot.command = req
    return robot.state()

@app.websocket("/ws/telemetry")
async def telemetry(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            await ws.send_json(robot.state())
            await asyncio.sleep(.2 if hands.enabled else 1)
    except WebSocketDisconnect: pass

@app.websocket("/ws/control")
async def control(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            data = await ws.receive_json()
            if data.get("type") == "stop":
                robot.command = Command(direction="stop")
            await ws.send_json({"ok": True, "state": robot.state()})
    except WebSocketDisconnect: pass
