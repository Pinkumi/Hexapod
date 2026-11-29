from pathlib import Path
from secrets import compare_digest
from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from .manager import ServoTestManager, SafetyChecklist
from ..robotics import api as simulation

ROOT = Path(__file__).resolve().parents[3]
manager = ServoTestManager(ROOT/'config')
router = APIRouter(prefix='/api/servo-tests', tags=['Servo Test Center'])


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid',allow_inf_nan=False)


class Prepare(Strict):
    servo: str
    checklist: SafetyChecklist


class Activate(Strict):
    authorization_id: str
    confirm_first_pulse: bool = False


class Move(Strict):
    delta: float = Field(ge=-2,le=2)


class Disable(Strict):
    secured: bool = False


class Reset(Strict):
    reviewed: bool = False


class Result(Strict):
    verified: bool
    observed_positive: bool = False
    observed_negative: bool = False
    correct_joint: bool = False
    note: str = Field(min_length=1,max_length=500)


class MappingUpdate(Strict):
    changes: dict


class ADCInput(Strict):
    channel: int = Field(ge=0,le=7)
    full_scale_v: float = Field(gt=0,le=30)
    offset_v: float = Field(default=0,ge=-2,le=2)
    minimum_v: float = Field(gt=0,le=20)
    maximum_v: float = Field(gt=0,le=25)
    max_drop_v: float = Field(gt=0,le=2)


class ADCSetup(Strict):
    verified_with_multimeter: bool
    ctrl: ADCInput
    load: ADCInput


def authorize(request, key, token):
    origin=request.headers.get('origin')
    if origin and origin.rstrip('/') != str(request.base_url).rstrip('/'):
        raise HTTPException(403,'Origen no permitido para control físico')
    try:
        expected=(ROOT/'config/local.servo-test-key').read_text().strip()
    except OSError:
        raise HTTPException(423,'Genera la clave local por SSH con scripts/servo_test_access.py')
    if len(expected)<32 or not key or not compare_digest(expected,key):
        raise HTTPException(403,'Clave local de pruebas físicas incorrecta')
    with simulation.robot.lock:
        try:
            simulation.robot.check_owner(token)
        except ValueError as exc:
            raise HTTPException(409,str(exc)) from exc


def invoke(fn,*args):
    try:
        return fn(*args)
    except (ValueError,KeyError,OSError) as exc:
        raise HTTPException(409,str(exc)) from exc


@router.get('/status')
def status():
    return manager.status()


@router.post('/diagnose')
def diagnose(request:Request,x_servo_key:str|None=Header(default=None),x_control_token:str|None=Header(default=None)):
    authorize(request,x_servo_key,x_control_token)
    return invoke(manager.diagnose)


@router.post('/mapping/{name}')
def mapping(name:str,req:MappingUpdate,request:Request,x_servo_key:str|None=Header(default=None),x_control_token:str|None=Header(default=None)):
    authorize(request,x_servo_key,x_control_token)
    return invoke(manager.update_mapping,name,req.changes)


@router.post('/prepare')
def prepare(req:Prepare,request:Request,x_servo_key:str|None=Header(default=None),x_control_token:str|None=Header(default=None)):
    authorize(request,x_servo_key,x_control_token)
    return invoke(manager.prepare,req.servo,req.checklist,x_control_token)


@router.post('/activate-reference')
def activate(req:Activate,request:Request,x_servo_key:str|None=Header(default=None),x_control_token:str|None=Header(default=None)):
    authorize(request,x_servo_key,x_control_token)
    return invoke(manager.activate,req.authorization_id,req.confirm_first_pulse,x_control_token)


@router.post('/move')
def move(req:Move,request:Request,x_servo_key:str|None=Header(default=None),x_control_token:str|None=Header(default=None)):
    authorize(request,x_servo_key,x_control_token)
    return invoke(manager.move,req.delta,x_control_token)


@router.post('/stop')
def stop():
    return invoke(manager.stop)


@router.post('/emergency')
def emergency():
    with simulation.robot.lock:
        simulation.robot.halt('Emergencia Servo Test Center',emergency=True)
    return invoke(manager.stop,True,'Emergencia Servo Test Center')


@router.post('/disable')
def disable(req:Disable,request:Request,x_servo_key:str|None=Header(default=None),x_control_token:str|None=Header(default=None)):
    authorize(request,x_servo_key,x_control_token)
    return invoke(manager.disable,req.secured)


@router.post('/result')
def result(req:Result,request:Request,x_servo_key:str|None=Header(default=None),x_control_token:str|None=Header(default=None)):
    authorize(request,x_servo_key,x_control_token)
    return invoke(manager.record_result,req.verified,req.observed_positive,req.observed_negative,req.correct_joint,req.note)


@router.post('/reset')
def reset(req:Reset,request:Request,x_servo_key:str|None=Header(default=None),x_control_token:str|None=Header(default=None)):
    authorize(request,x_servo_key,x_control_token)
    return invoke(manager.reset,req.reviewed)


@router.post('/adc')
def adc(req:ADCSetup,request:Request,x_servo_key:str|None=Header(default=None),x_control_token:str|None=Header(default=None)):
    authorize(request,x_servo_key,x_control_token)
    with manager.lock:
        if manager.output_possible or manager.state=='READY_FOR_CALIBRATION':
            raise HTTPException(409,'Configura ADC antes de preparar')
        if not req.verified_with_multimeter or req.ctrl.channel==req.load.channel:
            raise HTTPException(409,'Validar divisor y correspondencia CTRL/LOAD con multímetro')
        if any(s.minimum_v>=s.maximum_v for s in (req.ctrl,req.load)):
            raise HTTPException(422,'Umbrales ADC inconsistentes')
        manager.power.configure_adc(dict(ctrl=req.ctrl.model_dump(),load=req.load.model_dump()))
    return manager.status()


@router.get('/results')
def results(request:Request,x_servo_key:str|None=Header(default=None),x_control_token:str|None=Header(default=None)):
    authorize(request,x_servo_key,x_control_token)
    from collections import deque
    import json
    with manager.lock:
        if not manager.journal.exists():
            return {'events':[]}
        with manager.journal.open() as f:
            return {'events':[json.loads(line) for line in deque(f,maxlen=200)]}
