"""Máquina de estados de prueba individual. Ningún gesto/marcha accede a este emisor."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from collections import deque
import json
import os
import secrets
import threading
import time
from pydantic import BaseModel, ConfigDict, Field
from .mapping import MappingStore
from .pca import HardwareSession, SingleServoDriver
from .power import PowerMonitor
from ..robotics.servos import Trajectory


class SafetyChecklist(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    servo_supply_v: float = Field(ge=4.8, le=6.0)
    servo_voltage_compatible: bool
    usb_ctrl_supply_checked: bool
    polarity_checked: bool
    common_ground_checked: bool
    unloaded_and_secured: bool
    free_travel: bool
    physical_cutoff_accessible: bool
    ctrl_power_on: bool
    load_power_checked: bool
    head_cable_slack: bool = False
    head_out_of_order_authorized: bool = False
    channel_12_diagnostic: bool = False

    def require_safe(self, head=False):
        names = ('servo_voltage_compatible','usb_ctrl_supply_checked','polarity_checked',
                 'common_ground_checked','unloaded_and_secured','free_travel','physical_cutoff_accessible',
                 'ctrl_power_on','load_power_checked')
        if not all(getattr(self, n) for n in names):
            raise ValueError('Faltan comprobaciones del operador; no autorizar salida')
        if head and not self.head_cable_slack:
            raise ValueError('Confirmar holgura CSI/ultrasonido antes de cabeza')


class ServoTestManager:
    def __init__(self, directory, session_factory=None, power=None, clock=time.monotonic):
        self.directory = Path(directory)
        self.mapping = MappingStore(self.directory/'local.servo-mapping.json')
        self.journal = self.directory/'local.servo-tests.jsonl'
        self.session_factory = session_factory or (lambda: HardwareSession(self.directory/'local.servo-i2c.lock'))
        self.power = power or PowerMonitor()
        self.clock = clock
        self.lock = threading.RLock()
        self.session = self.driver = None
        self.state = 'DISARMED'
        self.selected = self.owner = self.authorization_id = None
        self.authorization_until = 0
        self.output_possible = False
        self.last_commanded = None
        self.pending = None
        self.current_motion = None
        self.run = None
        self.checklist = None
        self.last_diagnostics = None
        self.error = self.mapping.error
        self.events = deque(maxlen=25)
        self.abort = threading.Event()
        self.done = threading.Event()
        self.control_thread = self.monitor_thread = self.watchdog_thread = None
        self.last_tick = self.clock()
        self.last_power = None
        self.owner_alive = lambda token: False
        self.blocked_by_robot = lambda: False
        self.boot_id = secrets.token_hex(6)
        self._published = None
        self.status()

    def event(self, kind, **details):
        event = dict(timestamp=datetime.now(timezone.utc).isoformat(), boot_id=self.boot_id,
                     event=kind, servo=self.selected, state=self.state, **details)
        self.directory.mkdir(parents=True, exist_ok=True)
        with self.journal.open('a') as f:
            f.write(json.dumps(event,allow_nan=False)+'\n')
            f.flush()
            os.fsync(f.fileno())
        self.events.append(event)

    def _open(self):
        if self.session is None:
            self.session = self.session_factory()
            self.driver = SingleServoDriver(self.session.bus)

    def _close_if_idle(self):
        if self.session is not None and not self.output_possible:
            self.session.close()
            self.session = self.driver = None

    def diagnose(self):
        with self.lock:
            if self.output_possible or self.pending or self.state=='READY_FOR_CALIBRATION':
                raise ValueError('Cancela preparación/detén y deshabilita el único canal antes de diagnóstico completo')
            try:
                self.last_power = self.power.sample()
                self._open()
                devices = self.driver.inspect()
                self.last_diagnostics = dict(timestamp=datetime.now(timezone.utc).isoformat(),devices=devices,error=None)
            except (OSError, ValueError) as exc:
                self.last_diagnostics = dict(timestamp=datetime.now(timezone.utc).isoformat(),devices=None,error=str(exc))
            finally:
                self._close_if_idle()
            self.event('READ_ONLY_DIAGNOSTIC', diagnosis=self.last_diagnostics, power=self.last_power)
            return self.status()

    def update_mapping(self, name, changes):
        with self.lock:
            if self.output_possible or self.pending or self.state == 'READY_FOR_CALIBRATION':
                raise ValueError('Cancela preparación/deshabilita salida antes de editar')
            self.mapping.update(name, changes)
            self.event('MAPPING_UPDATED', name=name)
            return self.status()

    def _require_power(self):
        if self.last_power is None or self.clock()-self.last_power['timestamp'] > 2:
            raise ValueError('Diagnóstico eléctrico caducado')
        if self.last_power.get('error') or self.last_power.get('throttled') != 0:
            raise ValueError('Diagnóstico eléctrico no válido: '+str((self.last_power or {}).get('error')))

    def prepare(self, name, checklist, owner):
        with self.lock:
            if self.state in ('FAULT','EMERGENCY_STOP'):
                raise ValueError('Revisar fallo y reiniciar explícitamente')
            if self.output_possible or self.pending:
                raise ValueError('Un servo está activo; deshabilítalo antes de seleccionar otro')
            if self.blocked_by_robot():
                raise ValueError('Desarma primero el controlador de simulación')
            if not self.owner_alive(owner):
                raise ValueError('Sesión de control caducada')
            if self.mapping.error:
                raise ValueError('Configuración física inválida: '+self.mapping.error)
            servo = self.mapping.servos[name]
            checklist.require_safe(head=servo.leg is None)
            servo.require_ready()
            if not servo.reference_checked:
                raise ValueError('Confirmar referencia mecánica segura; no se presume posición actual')
            earlier = [s for s in self.mapping.servos.values() if s.leg and (servo.leg is None or s.leg < servo.leg)]
            if checklist.channel_12_diagnostic:
                if (name, servo.address, servo.channel) != ('leg2_coxa', 0x41, 12):
                    raise ValueError('Diagnóstico individual reservado al canal 12 de 0x41')
                profile = (servo.reference_angle, servo.reference_us, servo.offset, servo.us_per_degree)
                limits = (servo.minimum, servo.maximum)
                if profile != (90, 1500, 0, 10) or limits not in ((89, 91), (45, 90), (45, 120)) or servo.inverted:
                    raise ValueError('El diagnóstico del canal 12 requiere 90°/1500 µs y límites de 89–91°, 45–90° o 45–120°')
            early_head = servo.leg is None and checklist.head_out_of_order_authorized
            if any(s.physical_status != 'VERIFICADO' for s in earlier) and not (early_head or checklist.channel_12_diagnostic):
                raise ValueError('Termina las patas anteriores; cabeza anticipada requiere autorización específica')
            self.selected = self.owner = self.authorization_id = None
            try:
                self._open()
                devices = self.driver.assert_quiet()
                self.last_power = self.power.sample(self.session.bus)
                self._require_power()
                self.last_diagnostics = dict(devices=devices,error=None,timestamp=datetime.now(timezone.utc).isoformat())
            except Exception as exc:
                self.last_diagnostics=dict(devices=None,error=str(exc),timestamp=datetime.now(timezone.utc).isoformat())
                self._close_if_idle()
                raise
            self.selected, self.owner = name, owner
            self.checklist = checklist
            self.abort.clear()
            self.authorization_id = secrets.token_urlsafe(20)
            self.authorization_until = self.clock()+60
            self.state = 'READY_FOR_CALIBRATION'
            self.last_commanded = None
            self.error = None
            self.run = dict(id=secrets.token_hex(8), servo=name, leg=servo.leg, joint=servo.joint,
                            address=servo.address, channel=servo.channel, configuration=servo.model_dump(),
                            checklist=checklist.model_dump(), motions=[], result=None,
                            created_at=datetime.now(timezone.utc).isoformat())
            self.event('PREPARED_NO_PWM', run=self.run)
            return self.status(include_authorization=True)

    def activate(self, authorization_id, confirmed, owner):
        with self.lock:
            if self.state != 'READY_FOR_CALIBRATION' or not confirmed or not authorization_id or self.authorization_id != authorization_id:
                raise ValueError('Falta autorización explícita del primer pulso preparado')
            if self.clock() > self.authorization_until or self.owner != owner or not self.owner_alive(owner):
                raise ValueError('Preparación/autorización caducada')
            if self.abort.is_set() or self.blocked_by_robot():
                raise ValueError('Preparación cancelada/bloqueada')
            self._require_power()
            self.checklist.require_safe(head=self.mapping.servos[self.selected].leg is None)
            self.authorization_id = None  # consumir antes de tocar hardware; nunca reintentar automáticamente
            servo = self.mapping.servos[self.selected]
            self.event('FIRST_PULSE_AUTHORIZED', run_id=self.run['id'], reference_angle=servo.reference_angle,
                       pulse_us=servo.pulse(servo.reference_angle), power=deepcopy(self.last_power))
            self.output_possible = True  # ante fallo parcial se conserva estado desconocido
            try:
                self.driver.activate_reference(servo, lambda: self.abort.is_set() or not self.owner_alive(owner))
                self.last_commanded = servo.reference_angle
                self.state = 'CALIBRATING'
                servo.physical_status = 'EN PRUEBA'
                self.mapping.save()
                self.event('REFERENCE_COMMANDED_NOT_MEASURED', angle=self.last_commanded)
            except Exception as exc:
                self._fault(str(exc))
                raise ValueError('No se completó primer pulso; revisar hardware, sin reintento automático') from exc
            return self.status()

    def move(self, delta, owner):
        with self.lock:
            if self.state != 'CALIBRATING' or self.abort.is_set() or not self.output_possible:
                raise ValueError('No hay prueba individual activa/autorizada')
            if self.owner != owner or not self.owner_alive(owner):
                raise ValueError('Sesión de control caducada')
            if self.pending:
                raise ValueError('Espera a terminar el paso; no se encolan movimientos')
            if not 0 < abs(delta) <= 2:
                raise ValueError('Paso debe ser mayor que 0 y como máximo 2°')
            self._require_power()
            servo = self.mapping.servos[self.selected]
            target = self.last_commanded+delta
            trajectory = Trajectory(servo,self.last_commanded,target,self.clock())
            motion = dict(started_at=datetime.now(timezone.utc).isoformat(), start_angle=self.last_commanded,
                          target_angle=target, final_commanded=self.last_commanded, duration_s=None,
                          power_before=deepcopy(self.last_power), minimum_voltage=deepcopy(self.last_power.get('voltage')),
                          throttled=self.last_power.get('throttled'), completed=False, direction=1 if delta>0 else -1)
            self.event('STEP_REQUEST', run_id=self.run['id'], motion=motion)
            self.pending, self.current_motion = trajectory, motion
            return self.status()

    def _finish_motion(self, completed):
        if self.current_motion:
            self.current_motion['final_commanded'] = self.last_commanded
            self.current_motion['duration_s'] = max(0,self.clock()-self.pending.time) if self.pending else None
            self.current_motion['completed'] = completed
            self.run['motions'].append(self.current_motion)
            self.event('STEP_FINISHED' if completed else 'STEP_CANCELLED',run_id=self.run['id'],motion=self.current_motion)
        self.pending = self.current_motion = None

    def stop(self, emergency=False, reason='STOP operador'):
        # La bandera es visible incluso si una llamada I²C retiene el lock.
        self.abort.set()
        with self.lock:
            self.authorization_id = None
            self._finish_motion(False)
            if emergency:
                self.state = 'EMERGENCY_STOP'
            elif self.state not in ('FAULT','EMERGENCY_STOP'):
                self.state = 'STOPPED'
            self.event('EMERGENCY_STOP' if emergency else 'STOP', reason=reason,
                       output_may_hold=self.output_possible)
            self._close_if_idle()
            return self.status()

    def _fault(self, reason):
        self.abort.set()
        self.authorization_id = None
        self.error = reason
        self.state = 'FAULT' if self.state != 'EMERGENCY_STOP' else self.state
        try:
            self._finish_motion(False)
            self.event('FAULT', reason=reason, output_may_hold=self.output_possible)
            if self.selected and self.output_possible:
                self.mapping.servos[self.selected].physical_status='FALLÓ'
                self.mapping.servos[self.selected].last_result=reason
                self.mapping.save()
        except OSError:
            self.pending = self.current_motion = None
        # Nunca liberar todas las patas por un fallo de I²C/monitor: conservar PWM último conocido.

    def disable(self, secured):
        with self.lock:
            if not secured:
                raise ValueError('Confirmar servo/robot sujeto antes de cortar su señal')
            self.abort.set()
            self._finish_motion(False)
            if self.driver and self.output_possible:
                try:
                    self.driver.disable_selected()
                    self.event('SELECTED_OUTPUT_DISABLED')
                except OSError as exc:
                    self._fault(str(exc))
                    raise ValueError('No se confirmó corte de señal; usar corte físico LOAD') from exc
            self.output_possible = False
            self._close_if_idle()
            self.authorization_id = None
            if self.state not in ('FAULT','EMERGENCY_STOP'):
                self.state = 'DISARMED'
            return self.status()

    def record_result(self, verified, observed_positive, observed_negative, correct_joint, note):
        with self.lock:
            if not self.run or self.last_commanded is None:
                raise ValueError('No hay prueba física ejecutada que confirmar')
            if self.pending:
                raise ValueError('Espera fin del paso o pulsa DETENER')
            if self.run['result'] is not None:
                raise ValueError('Resultado ya registrado')
            if verified:
                directions={m['direction'] for m in self.run['motions'] if m['completed']}
                if directions != {-1,1} or not (observed_positive and observed_negative and correct_joint):
                    raise ValueError('Confirmar visualmente canal correcto y ambos sentidos; deben existir dos pasos completados')
                if self.state in ('FAULT','EMERGENCY_STOP'):
                    raise ValueError('No marcar verificado durante un fallo/emergencia')
            result='VERIFICADO' if verified else 'FALLÓ'
            record=dict(self.run, result=result, operator_note=note, observed_positive=observed_positive,
                        observed_negative=observed_negative, correct_joint=correct_joint,
                        finished_at=datetime.now(timezone.utc).isoformat())
            self.event('OPERATOR_RESULT', record=record)
            servo=self.mapping.servos[self.selected]
            servo.physical_status=result
            servo.calibration='PROVISIONAL' if verified else 'PENDING'
            servo.last_result=note
            self.mapping.save()
            self.run['result']=result
            self.abort.set()
            self.state='STOPPED' if self.state not in ('FAULT','EMERGENCY_STOP') else self.state
            return self.status()

    def reset(self, reviewed):
        with self.lock:
            if not reviewed or self.output_possible:
                raise ValueError('Revisa fallo y deshabilita el canal seleccionado antes de reiniciar')
            self._close_if_idle()
            self.state='DISARMED'
            self.error=self.mapping.error
            self.authorization_id=self.selected=self.owner=None
            self.checklist=None
            self.last_commanded=None
            self.abort.set()
            self.event('RESET_DISARMED')
            return self.status()

    def blocks_other_control(self):
        return self.output_possible or self.state in ('READY_FOR_CALIBRATION','CALIBRATING','FAULT','EMERGENCY_STOP')

    def tick(self):
        with self.lock:
            now=self.clock()
            if self.state in ('READY_FOR_CALIBRATION','CALIBRATING'):
                if self.abort.is_set():
                    self._fault('Watchdog/STOP: orden cancelada')
                elif not self.owner_alive(self.owner):
                    self.stop(reason='Watchdog: sesión del operador caducada')
                elif self.state=='READY_FOR_CALIBRATION' and now>self.authorization_until:
                    self.stop(reason='Preparación caducada')
            if self.pending and self.state=='CALIBRATING' and not self.abort.is_set():
                self._require_power()
                angle, done=self.pending.at(now)
                self.driver.write(self.mapping.servos[self.selected], self.mapping.servos[self.selected].pulse(angle))
                self.last_commanded=angle
                if done:
                    self._finish_motion(True)
            self.last_tick=self.clock()

    def start(self):
        if self.control_thread and self.control_thread.is_alive():
            return
        if not self.output_possible:
            self.state='DISARMED'
            self.authorization_id=None
            self.abort.set()
        try:
            self.event('SERVER_START_DISARMED', output_may_hold=self.output_possible)
        except OSError as exc:
            self.error=str(exc)
            self.state='FAULT'
        self.done.clear()
        self.last_tick=self.clock()
        self.control_thread=threading.Thread(target=self._control,daemon=True,name='servo-test-control')
        self.monitor_thread=threading.Thread(target=self._monitor,daemon=True,name='servo-test-power')
        self.watchdog_thread=threading.Thread(target=self._watchdog,daemon=True,name='servo-test-watchdog')
        self.control_thread.start();self.monitor_thread.start();self.watchdog_thread.start()

    def _control(self):
        while not self.done.wait(.02):
            try:
                self.tick()
            except Exception as exc:
                with self.lock:
                    self._fault(str(exc))

    def _monitor(self):
        while not self.done.wait(.5):
            if self.session is None or self.state=='DISARMED':
                continue
            # Lectura externa fuera del lock: STOP no espera a vcgencmd/dmesg.
            try:
                sample=self.power.sample()
                with self.lock:
                    if self.session and self.power.adc_config:
                        # Solo ADC configurado/validado; escrituras de selección ADC no son PWM.
                        sample=self.power.read_adc(self.session.bus)
                    self.last_power=sample
                    if self.session:
                        self.driver.check_connection()
                    if sample.get('error'):
                        self._fault(sample['error'])
                    if self.current_motion and sample.get('voltage'):
                        old=self.current_motion['minimum_voltage'] or sample['voltage']
                        self.current_motion['minimum_voltage']={k:min(v,old[k]) for k,v in sample['voltage'].items()}
                        self.current_motion['throttled']=sample['throttled']
            except Exception as exc:
                with self.lock:
                    self._fault(str(exc))

    def _watchdog(self):
        while not self.done.wait(.1):
            if (self.output_possible or self.state=='READY_FOR_CALIBRATION') and self.clock()-self.last_tick>.5:
                self.abort.set()  # no esperar bus bloqueado; nunca intentar I²C desde el watchdog

    def close(self):
        self.abort.set()
        self.done.set()
        for thread in (self.control_thread,self.monitor_thread,self.watchdog_thread):
            if thread:
                thread.join(2)
        with self.lock:
            self._finish_motion(False)
            if self.session:
                # Cerrar descriptor no corta PWM. Se informa al operador y no se reanuda.
                self.event('SHUTDOWN',output_may_hold=self.output_possible)
                self.session.close()
                self.session=self.driver=None
            self.state='DISARMED'
            self.authorization_id=None

    def status(self, include_authorization=False):
        if not self.lock.acquire(blocking=False):
            cached=deepcopy(self._published)
            cached['controller_busy']=True
            cached['abort_requested']=self.abort.is_set()
            cached['output_may_hold']=self.output_possible
            cached['moving']=self.pending is not None
            return cached
        try:
            data=dict(state=self.state,selected=self.selected,output_may_hold=self.output_possible,
                      target_angle=self.pending.end if self.pending else self.last_commanded,
                      commanded_angle=self.last_commanded,measured_angle=None,moving=self.pending is not None,
                      error=self.error,diagnostics=deepcopy(self.last_diagnostics),power=deepcopy(self.last_power),
                      verified=sum(s.physical_status=='VERIFICADO' for s in self.mapping.servos.values()),
                      servos=[s.model_dump() for s in self.mapping.servos.values()],events=list(self.events)[-5:],
                      abort_requested=self.abort.is_set(),hardware='REAL_INDIVIDUAL_TEST_ONLY',
                      walking_enabled=False,gestures_can_move=False)
            servo=self.mapping.servos.get(self.selected)
            data['reference_pulse_us']=servo.pulse(servo.reference_angle) if servo and servo.reference_checked else None
            data['controller_busy']=False
            self._published=deepcopy(data)
            if include_authorization:
                data['authorization_id']=self.authorization_id
            return data
        finally:
            self.lock.release()
