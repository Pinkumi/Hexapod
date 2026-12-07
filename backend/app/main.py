"""Cámara/IA, movimiento (simulación por defecto) y Servo Test Center."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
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
from .motion.api import robot, router as robot_router
from .commissioning.api import router as servo_router
from .commissioning import api as commissioning

ROOT = Path(__file__).resolve().parents[2]


def robot_state():
    result = dict(motion=robot.snapshot())
    result["servo_tests"] = commissioning.manager.status()
    result["servo_test_output_may_hold"] = commissioning.manager.output_possible
    result.update(camera=camera.status(), vision=vision.status(), hands=hands.status(),
                  timestamp=datetime.now(timezone.utc).isoformat())
    return result

vision = VisionService(camera)
hands = HandService(camera)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Arranca DESARMADO y en SIMULACIÓN. No se inicializa hardware de servos.
    robot.hand_source = hands.status
    robot.vision_source = vision.status
    robot.start()
    commissioning.manager.owner_alive = lambda token: bool(token and token == robot.owner and robot.clock() < robot.owner_expires)
    commissioning.manager.blocked_by_robot = lambda: robot.armed or robot.emergency or robot.physical
    robot.external_blocker = commissioning.manager.blocks_other_control
    robot.on_emergency = lambda reason: commissioning.manager.stop(emergency=True, reason=reason)
    commissioning.manager.start()
    yield
    await run_in_threadpool(commissioning.manager.close)
    await run_in_threadpool(robot.close)
    await run_in_threadpool(hands.stop)
    await run_in_threadpool(vision.stop)
    await run_in_threadpool(camera.stop)

app = FastAPI(title="HexaVision", version="0.9.0rc2", lifespan=lifespan)
app.include_router(robot_router)
app.include_router(servo_router)
app.mount('/static', StaticFiles(directory=ROOT / 'frontend'), name='static')


@app.middleware("http")
async def revalidate_panel(request, call_next):
    """El panel cambia con cada versión: el navegador debe revalidar (ETag) en vez de usar copias viejas."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response

@app.get("/")
async def index(): return FileResponse(ROOT / "frontend/index.html")

@app.get("/api/health")
async def health(): return {"ok": True, "mode": robot.mode_name, "state": robot.state}

@app.get("/api/system")
@app.get("/api/robot/state")
async def state(): return robot_state()

@app.get("/api/sensors")
async def sensors(): return robot_state()["sensors"]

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
    profile: Literal["ECO", "BALANCED", "PERFORMANCE", "SEGUIMIENTO"] = "ECO"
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

@app.websocket("/ws/telemetry")
async def telemetry(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            await ws.send_json(robot_state())
            await asyncio.sleep(.2)
    except WebSocketDisconnect: pass

@app.websocket("/ws/control")
async def control(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            data = await ws.receive_json()
            if data.get("type") == "stop":
                with robot.lock:
                    robot.halt("STOP WebSocket")
                await run_in_threadpool(commissioning.manager.stop)
            await ws.send_json({"ok": True, "state": robot_state()})
    except WebSocketDisconnect: pass
