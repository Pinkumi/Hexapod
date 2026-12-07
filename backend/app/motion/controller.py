"""Máquina de estados única del movimiento. La web y la visión solo piden acciones.

Prioridad: emergencia > batería > inclinación > obstáculo > STOP > control manual >
gestos > seguimiento. El ciclo de control corre a 50 Hz en su propio hilo,
separado de la visión; un watchdog independiente detecta si se bloquea.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from enum import StrEnum
import math
import secrets
import threading
import time

from .config import (ALL_JOINTS, HEAD_JOINTS, LEG_JOINTS, ConfigStore, effective_limits, physical_blockers)
from .executor import Executor
from .kinematics import Kinematics, MotionRejected
from .output import PhysicalOutput, SimulatedOutput
from .planner import DIRECTIONS, FRONT_LEGS, Planner
from .safety import BatteryGuard, UltrasonicFilter, tilt_exceeded
from .sensors import PhysicalSensors, SimulatedSensors


class State(StrEnum):
    DESARMADO = 'DESARMADO'
    INACTIVO = 'INACTIVO'
    MANUAL = 'MANUAL'
    SIGUIENDO = 'SIGUIENDO'
    PAUSADO_PALMA = 'PAUSADO_PALMA'
    EVITANDO = 'EVITANDO'
    ACCION = 'ACCION'
    BLOQUEADO = 'BLOQUEADO'


ACTIONS = ('levantarse', 'agacharse', 'subir', 'bajar', 'bailar', 'saludar', 'girar', 'desplazar_peso',
           'levantar_pata', 'recentrar')
# Dirección de movimiento (°, positivo a la izquierda) que la cabeza puede mirar.
SEEN_TOLERANCE_DEG = 0


class MotionController:
    State = State

    def __init__(self, store: ConfigStore, clock=time.monotonic, sensors=None, physical_factory=None):
        self.clock = clock
        self.lock = threading.RLock()
        self.store = store
        self.kin = Kinematics(store.config)
        self.physical = False
        self.planner = Planner(self.kin, store.config, self.limits)
        self.output = SimulatedOutput()
        self.sim_sensors = sensors or SimulatedSensors()
        self.sensors = self.sim_sensors
        self.physical_factory = physical_factory
        self.executor = Executor()
        self.battery = BatteryGuard(store.config.battery)
        self.ultra = UltrasonicFilter(store.config.obstacle)
        self.state = State.DESARMADO
        self.armed = self.emergency = False
        self.block_reason = None
        self.stop_reason = 'Inicio: modo SIMULACIÓN, desarmado'
        self.notice = None
        self.owner = None
        self.owner_expires = 0.0
        self.events = deque(maxlen=80)
        self.manual = None          # {'direction', 'deadline'}
        self.current = None         # descripción de la acción en curso
        self.after_plan = None      # función a ejecutar al terminar el plan
        self.version = 0
        self.posture = 'PISO'
        self.body_dz = 0.0
        self.feet = self._initial_feet()
        self.angles = self.kin.inverse(self.feet)
        self.head = {'head_pan': 90.0, 'head_tilt': 90.0}
        self.head_target = dict(self.head)
        self.head_still_since = 0.0
        self.sensor_data = {}
        self.cycle_cache = {}
        self.external_blocker = lambda: False
        self.vision_source = None
        self.hand_source = None
        self.follow = None          # se crea al final del constructor
        self.gestures = None        # módulo de gestos (fase 6)
        self.avoidance = None       # módulo de obstáculos (fase 7)
        self.on_emergency = None    # aviso al Servo Test Center
        self.last_tick = self.clock()
        self.jitter_ms = self.max_jitter_ms = 0.0
        self.fault = None
        self._stop = threading.Event()
        self._thread = self._watchdog = None
        self._background = ThreadPoolExecutor(max_workers=1, thread_name_prefix='hexavision-planner')
        self.heartbeat = None       # escritor de latido para el watchdog externo (fase 4)
        self._pending_sit = False
        self._jobs = {}
        self._last_connection_check = 0.0
        self.sensor_factory = None  # (bus, config) -> sensores físicos; lo fija la API
        self.led_link = None        # enlace con el servicio de LEDs (opcional)
        from .follow import Follower
        from .gestures import GestureEngine
        from .avoidance import Avoidance
        self.follow = Follower(self)
        self.gestures = GestureEngine(self)
        self.avoidance = Avoidance(self)

    # --- utilidades -------------------------------------------------------
    @property
    def config(self):
        return self.store.config

    def limits(self, name):
        return effective_limits(self.config, name, self.physical)

    def log(self, message):
        self.events.append(dict(time=round(self.clock(), 2), message=message))

    def _initial_feet(self):
        try:
            _, radius, *_ = self.planner.stand_up_options()
            self.posture = 'PISO'
            return self.planner.floor_feet(radius)
        except MotionRejected as exc:
            self.notice = f'Levantarse no cabe en los límites: {exc}'
            self.posture = 'DE_PIE'
            return self.planner.neutral(0)

    def rebuild(self):
        """Tras cambiar configuración: nuevas guardas y caché de ciclos vacía."""
        self.kin = Kinematics(self.config)
        self.planner = Planner(self.kin, self.config, self.limits)
        self.battery.params = self.config.battery
        self.ultra.params = self.config.obstacle
        self.cycle_cache.clear()

    @property
    def moving(self):
        return self.executor.busy

    # --- lease exclusivo --------------------------------------------------
    def claim(self, token=None):
        now = self.clock()
        if self.owner and now < self.owner_expires and token != self.owner:
            raise ValueError('Otro cliente tiene el control')
        if not self.owner or now >= self.owner_expires or token != self.owner:
            if self.moving:
                self.stop('Control adquirido por otro cliente')
            self.owner = secrets.token_urlsafe(24)
            self.log('Control exclusivo adquirido')
        self.owner_expires = now + self.config.safety.lease_s
        return self.owner

    def check_owner(self, token):
        if not token or token != self.owner or self.clock() >= self.owner_expires:
            raise ValueError('Adquiere o renueva el control exclusivo')
        self.owner_expires = self.clock() + self.config.safety.lease_s

    # --- armado y paradas -------------------------------------------------
    def arm(self, token):
        self.check_owner(token)
        if self.external_blocker():
            raise ValueError('Servo Test Center activo: deshabilita y cierra la prueba individual')
        if self.emergency or self.state == State.BLOQUEADO:
            raise ValueError(f'Bloqueado: {self.block_reason}. Rearma primero')
        if self.physical and not set(ALL_JOINTS) <= self.output.enabled:
            raise ValueError('Modo físico: activa las seis patas y la cabeza (escalonado) antes de armar')
        self.armed = True
        self.state = State.INACTIVO
        self.log(f'Armado en {self.mode_name}')

    @property
    def mode_name(self):
        return 'FISICO' if self.physical else 'SIMULACION'

    def disarm(self, reason='Desarmado'):
        if self.moving:
            self.stop(reason)
        self.armed = False
        self.manual = None
        if self.state != State.BLOQUEADO:
            self.state = State.DESARMADO
        if self.follow:
            self.follow.cancel()
        self.log(reason + ('; PWM retenido: el robot conserva la postura' if self.physical else ''))

    def stop(self, reason='STOP'):
        """STOP: termina de apoyar la pata levantada y mantiene la postura."""
        self.manual = None
        self.after_plan = None
        self.version += 1
        if self.follow:
            self.follow.cancel()
        if self.avoidance:
            self.avoidance.cancel()
        if self.executor.busy:
            self.executor.request_stop(self.planner.land)
        self.stop_reason = reason
        if self.state not in (State.DESARMADO, State.BLOQUEADO):
            self.state = State.INACTIVO if self.armed else State.DESARMADO
        self.log(f'STOP: {reason}')

    def emergency_stop(self, reason='EMERGENCIA'):
        """Corta los servos de inmediato. En físico el robot cae."""
        self.version += 1
        self.emergency = True
        self.armed = False
        self.manual = None
        self.after_plan = None
        self.executor.clear()
        if self.follow:
            self.follow.cancel()
        if self.avoidance:
            self.avoidance.cancel()
        try:
            self.output.disable_all()
        finally:
            self.block(reason)
            self.stop_reason = reason
            if self.physical:
                self.notice = 'EMERGENCIA: servos sin señal. El robot pudo caer; revisa antes de reactivar.'
                self.posture = 'DESCONOCIDA'
            self.log(f'EMERGENCIA: {reason}')
            if self.on_emergency:
                try:
                    self.on_emergency(reason)
                except Exception as exc:  # el aviso nunca impide el corte
                    self.log(f'Aviso al banco falló: {exc}')

    def block(self, reason):
        self.state = State.BLOQUEADO
        self.block_reason = reason

    def halt(self, reason='STOP', emergency=False, disarm=False):
        """Compatibilidad con el Servo Test Center y /ws/control."""
        if emergency:
            self.emergency_stop(reason)
        elif disarm:
            self.disarm(reason)
        else:
            self.stop(reason)

    def reset(self, token):
        """Rearma un bloqueo si la causa desapareció. Queda DESARMADO."""
        self.check_owner(token)
        if self.moving:
            raise ValueError('Espera a que termine de apoyar')
        now = self.clock()
        if self.battery.latched:
            self.battery.try_rearm(now)
        if tilt_exceeded(self.sensor_data.get('imu'), self.config.safety.tilt_limit_deg):
            raise ValueError('La inclinación sigue por encima del límite')
        if self.physical and self.emergency:
            self.notice = 'Servos cortados: vuelve a activar cada pata con el robot sobre soporte'
            self._activation_pose()
        self.emergency = False
        self.fault = None
        self.block_reason = None
        self.armed = False
        self.state = State.DESARMADO
        self.log('Rearme: queda DESARMADO')

    # --- modo físico -----------------------------------------------------------
    def _activation_pose(self):
        """Postura del primer pulso: cada servo a 90° de servo (1500 µs), su última referencia en el banco.

        Es la postura con menor salto esperable. Queda como postura INTERMEDIA: sobre el
        soporte, «Agacharse» lleva las patas a la postura de piso por una trayectoria validada.
        """
        angles = {}
        for name in ALL_JOINTS:
            joint = self.config.joints[name]
            value = 90 - (joint.sign or 1) * joint.trim_deg
            low, high = self.limits(name)
            if not low <= value <= high:
                raise MotionRejected(f'{name}: 90° de servo ({value:.1f}° geométricos) fuera de límites {low:.0f}–{high:.0f}°')
            angles[name] = value
        legs = {n: angles[n] for n in LEG_JOINTS}
        self.feet = [tuple(p) for p in self.kin.forward(legs)]
        self.angles = legs
        self.head = {n: angles[n] for n in HEAD_JOINTS}
        self.head_target = dict(self.head)
        self.posture, self.body_dz = 'INTERMEDIA', 0.0

    def set_physical(self, enable, token, secured=False):
        """Cambia SIMULACIÓN ↔ FÍSICO. Nunca envía pulsos: la activación es aparte y por grupo."""
        self.check_owner(token)
        if self.armed or self.moving:
            raise ValueError('Desarma y espera a que termine el movimiento')
        if enable == self.physical:
            return
        if enable:
            blockers = physical_blockers(self.config)
            if blockers:
                raise ValueError('Modo físico bloqueado: ' + '; '.join(blockers))
            if self.emergency or self.state == State.BLOQUEADO:
                raise ValueError(f'Bloqueado: {self.block_reason}')
            if self.external_blocker():
                raise ValueError('Servo Test Center activo: deshabilita su canal primero')
            if self.physical_factory is None:
                raise ValueError('Salida física no disponible en este proceso')
            output = self.physical_factory()          # sesión exclusiva + lectura de registros, sin PWM
            previous = (self.physical, self.output, self.sensors)
            try:
                self.physical, self.output = True, output
                self.sensors = self.sensor_factory(output.bus, self.config) if self.sensor_factory else \
                    PhysicalSensors(output.bus, self.config)
                self.rebuild()
                self._activation_pose()
            except Exception:
                self.physical, self.output, self.sensors = previous
                output.close()
                self.rebuild()
                raise
            self.battery = BatteryGuard(self.config.battery)
            self.notice = ('Modo FÍSICO: con el robot sobre soporte, activa cada pata y la cabeza (primer pulso a 90° de servo). '
                           'Después, aún sobre el soporte, Agacharse; apóyalo en el piso y Levantarse.')
            self.log('Modo FÍSICO seleccionado; ninguna salida activa todavía')
        else:
            if self.output.enabled and not secured:
                raise ValueError('Confirma que el robot está apoyado o sujeto: se retirarán las señales')
            self.output.close()
            self.output = SimulatedOutput()
            self.physical = False
            self.sensors = self.sim_sensors
            self.battery = BatteryGuard(self.config.battery)
            self.rebuild()
            self.feet = self._initial_feet()
            self.angles = self.kin.inverse(self.feet)
            self.notice = None
            self.log('Modo SIMULACIÓN; señales físicas retiradas')

    def activate_group(self, group, token, supported):
        """Primer pulso escalonado: una pata (o la cabeza) por vez, con el robot sobre soporte."""
        self.check_owner(token)
        if not self.physical:
            raise ValueError('Solo en modo FÍSICO')
        if not supported:
            raise ValueError('Confirma que el robot está sobre un soporte con las patas libres')
        if self.armed or self.moving or self.emergency or self.state == State.BLOQUEADO:
            raise ValueError('Activa con el robot desarmado, quieto y sin bloqueo')
        ok, reason = self.battery.can_start(self.clock())
        if not ok:
            raise ValueError(reason)
        if group == 'head':
            names, values = list(HEAD_JOINTS), dict(self.head)
        elif group in {f'leg{n}' for n in range(1, 7)}:
            names = [f'{group}_{j}' for j in ('coxa', 'femur', 'tibia')]
            values = {n: self.angles[n] for n in names}
        else:
            raise ValueError('Grupo desconocido')
        if set(names) <= self.output.enabled:
            raise ValueError('Ese grupo ya está activo')
        for name, value in values.items():
            low, high = self.limits(name)
            if not low <= value <= high:
                raise ValueError(f'{name}: {value:.1f}° fuera de límites físicos {low:.0f}–{high:.0f}°')
        self.output.activate(names, values, self.config)
        self.log(f'Primer pulso: {group} ({", ".join(f"{n} {values[n]:.1f}°" for n in names)})')

    # --- comprobaciones para iniciar movimiento -----------------------------
    def _require_can_move(self, need_standing=True):
        if self.emergency or self.state == State.BLOQUEADO:
            raise ValueError(f'Bloqueado: {self.block_reason}')
        if not self.armed:
            raise ValueError('Arma el robot primero')
        if self.external_blocker():
            raise ValueError('Servo Test Center activo')
        ok, reason = self.battery.can_start(self.clock())
        if not ok:
            raise ValueError(reason)
        if tilt_exceeded(self.sensor_data.get('imu'), self.config.safety.tilt_limit_deg):
            raise ValueError('Inclinación por encima del límite')
        if need_standing and self.posture != 'DE_PIE':
            raise ValueError('El robot no está de pie: usa Levantarse')

    def _start(self, plan, state, description, after=None):
        if self.executor.busy:
            raise ValueError('Hay un movimiento en curso: espera o pulsa STOP')
        self.executor.start(plan, self.clock())
        self.state = state
        self.current = dict(name=description, plan=plan.summary())
        self.after_plan = after
        self.battery.motion_started()
        self.version += 1
        self.log(f'{description}: {plan.summary()["duration_s"]} s, {len(plan.segments)} segmentos'
                 + (f' · {plan.note}' if plan.note else ''))

    def _plan_outside_lock(self, build):
        """Planifica sin retener el lock del ciclo de control (puede tardar ~0,3 s por ciclo)."""
        with self.lock:
            version, feet, dz = self.version, [tuple(p) for p in self.feet], self.body_dz
        plan = build(feet, dz)
        with self.lock:
            if self.version != version or any(math.dist(a, b) > 1e-6 for a, b in zip(feet, self.feet)):
                raise ValueError('El estado cambió mientras se planificaba; repite la orden')
        return plan

    def cycle_key(self, direction_deg, length, turn=0.0):
        return (round(direction_deg, 1), round(length, 1), round(turn, 2), round(self.body_dz, 1),
                round(self.planner.speed_dps(), 2), self.physical)

    def cached_cycle(self, direction_deg, length, turn=0.0, start=None):
        """Ciclo desde la postura neutral (o desde `start`). Si falta, se calcula en segundo plano."""
        key = self.cycle_key(direction_deg, length, turn)
        if start is not None:
            key = key + (tuple(round(v, 1) for p in start for v in p),)
        plan = self.cycle_cache.get(key)
        if plan is None and key not in self._jobs:
            feet = [tuple(p) for p in start] if start is not None else self.planner.neutral(self.body_dz)
            dz, planner = self.body_dz, self.planner

            def job():
                try:
                    result = planner.cycle(feet, dz, direction_deg, length, turn)
                    with self.lock:
                        if len(self.cycle_cache) > 64:
                            self.cycle_cache.clear()
                        self.cycle_cache[key] = result
                except MotionRejected as exc:
                    with self.lock:
                        self.log(f'Ciclo rechazado: {exc}')
                finally:
                    with self.lock:
                        self._jobs.pop(key, None)
            self._jobs[key] = self._background.submit(job)
        return plan

    def at_neutral(self, feet=None):
        neutral = self.planner.neutral(self.body_dz)
        return all(math.dist(a, b) < .05 for a, b in zip(feet or self.feet, neutral))

    # --- órdenes manuales ---------------------------------------------------
    def direction_info(self, direction_deg):
        """Si la cabeza puede apuntar a esa dirección; si no, solo pasos cortos (zona no vista)."""
        pan = self.config.joints['head_pan']
        low, high = self.limits('head_pan')
        target = 90 + direction_deg
        seen = low - SEEN_TOLERANCE_DEG <= target <= high + SEEN_TOLERANCE_DEG
        length = self.config.motion.step_mm if seen else min(self.config.motion.step_mm, self.config.motion.unseen_step_mm)
        return dict(seen=seen, length=length, head_pan=min(high, max(low, target)), sign_known=pan.sign is not None)

    def manual_step(self, direction, token, hold=False):
        """Un toque = un ciclo. Mantener = latidos cada <500 ms; sin latido, STOP."""
        with self.lock:
            self.check_owner(token)
            if direction not in DIRECTIONS:
                raise ValueError('Dirección desconocida')
            if hold and self.manual and self.manual['direction'] == direction and not self.executor.stopping \
                    and (self.executor.busy or self.avoidance.phase == 'pending'):
                self.manual['deadline'] = self.clock() + self.config.safety.manual_timeout_s
                return
            self._require_can_move()
            if self.executor.busy:
                raise ValueError('Hay un movimiento en curso: espera o pulsa STOP')
            if self.follow:
                self.follow.cancel()  # cualquier orden manual cancela el seguimiento
            angle = DIRECTIONS[direction]
            info = self.direction_info(angle)
            go = self._check_obstacle(angle, info)
            key = self.cycle_key(angle, info['length'])
            neutral = self.at_neutral()
            plan = self.cycle_cache.get(key) if neutral else None
            version, feet, dz, planner = self.version, [tuple(p) for p in self.feet], self.body_dz, self.planner
        if plan is None:
            plan = planner.cycle(feet, dz, angle, info['length'])
        if hold and key not in self.cycle_cache:
            repeat = plan if neutral else planner.cycle(planner.neutral(dz), dz, angle, info['length'])
            with self.lock:
                self.cycle_cache[key] = repeat
        with self.lock:
            if self.version != version or self.executor.busy:
                raise ValueError('El estado cambió mientras se planificaba; repite la orden')
            self._require_can_move()
            if neutral:
                self.cycle_cache[key] = plan
            if self.state in (State.SIGUIENDO, State.PAUSADO_PALMA, State.EVITANDO):
                self.state = State.INACTIVO
            description = f'Paso {direction.replace("_", " ")}' + ('' if info['seen'] else ' (zona no vista: paso corto)')
            manual = dict(direction=direction, angle=angle, hold=hold, seen=info['seen'],
                          deadline=self.clock() + self.config.safety.manual_timeout_s)
            if go == 'wait':
                self.avoidance.queue(plan, description, manual)
                return
            self.avoidance.cancel()
            self._start(plan, State.MANUAL, description)
            self.manual = manual

    def manual_release(self, token):
        self.check_owner(token)
        if self.manual and self.manual.get('hold'):
            self.stop('Botón soltado')

    def _check_obstacle(self, angle, info):
        """Obstáculo a menos del umbral en la dirección de avance: no inicia."""
        if self.avoidance:
            return self.avoidance.check_start(angle, info)
        if not info['seen']:
            return
        cm, reason = self.ultra.reading(self.clock())
        if cm is None:
            raise ValueError(f'No hay distancia válida hacia el frente: {reason}')
        if cm < self.config.obstacle.stop_cm:
            raise ValueError(f'Obstáculo a {cm:.0f} cm')

    # --- seguimiento -----------------------------------------------------------
    def follow_start(self, token, vision):
        self.check_owner(token)
        self._require_can_move()
        if self.executor.busy:
            raise ValueError('Hay un movimiento en curso: espera o pulsa STOP')
        selected = (vision or {}).get('head_target') or {}
        chosen = selected.get('id') if selected.get('enabled') and selected.get('class') == 'person' else None
        self.follow.start(vision, chosen)

    def follow_stop(self, token):
        self.check_owner(token)
        if self.follow.active:
            self.follow.finish('Dejar de seguir (web)')

    def follow_resume(self, token, vision):
        self.check_owner(token)
        self._require_can_move()
        self.follow.resume(vision)

    def follow_calibrate(self, token, vision, distance_m):
        self.check_owner(token)
        if self.physical or self.moving:
            raise ValueError('Calibra la distancia en SIMULACIÓN y quieto (la persona de pie a distancia medida)')
        focal = self.follow.calibrate_distance(vision, distance_m)

        def mutate(config):
            config.follow.focal_px = focal
            config.follow.distance_calibrated = True
        self.store.apply(mutate)
        self.log(f'Distancia calibrada: focal efectiva {focal:.0f} px')
        return focal

    # --- gestos (se llaman dentro del ciclo: la planificación va en segundo plano) ---
    def _background_start(self, build, state, description, after=None):
        self._require_can_move()
        if self.executor.busy:
            raise ValueError('hay un movimiento en curso')
        version, feet, dz = self.version, [tuple(p) for p in self.feet], self.body_dz

        def job():
            try:
                plan = build(feet, dz)
            except ValueError as exc:
                with self.lock:
                    self.log(f'{description} rechazado: {exc}')
                return
            with self.lock:
                if self.version != version or self.executor.busy:
                    self.log(f'{description} descartado: el estado cambió')
                    return
                try:
                    self._require_can_move()
                    self._start(plan, state, description, after)
                except ValueError as exc:
                    self.log(f'{description} rechazado: {exc}')
        self._background.submit(job)

    def gesture_action(self, name, params):
        self._background_start(lambda feet, dz: self._build(name, params, feet, dz), State.ACCION,
                               f'Gesto: {name}')

    def gesture_step(self, direction):
        angle = DIRECTIONS[direction]
        info = self.direction_info(angle)
        if self._check_obstacle(angle, info) == 'wait':
            raise ValueError('apuntando la cabeza: repite el gesto')
        self._background_start(lambda feet, dz: self.planner.cycle(feet, dz, angle, info['length']), State.MANUAL,
                               f'Gesto: paso {direction}' + ('' if info['seen'] else ' (zona no vista)'))

    # --- acciones ------------------------------------------------------------
    def request_action(self, name, params, token):
        with self.lock:
            self.check_owner(token)
            if name not in ACTIONS:
                raise ValueError('Acción desconocida')
            self._require_can_move(need_standing=name not in ('levantarse', 'agacharse'))
            if self.executor.busy:
                raise ValueError('Hay un movimiento en curso: espera o pulsa STOP')
            if name == 'levantarse' and self.posture == 'DE_PIE':
                raise ValueError('Ya está de pie')
            if name == 'agacharse' and self.posture == 'PISO':
                raise ValueError('Ya está en el piso')
            if self.posture == 'DESCONOCIDA':
                raise ValueError('Postura desconocida tras un corte: reactiva las patas sobre soporte')
            if self.follow:
                self.follow.cancel()
        plan = self._plan_outside_lock(lambda feet, dz: self._build(name, params, feet, dz))
        with self.lock:
            self._require_can_move(need_standing=name not in ('levantarse', 'agacharse'))
            after = None
            if name == 'levantarse':
                after = self._stood_up
            elif name == 'agacharse':
                after = self._sat_down
            self._start(plan, State.ACCION, name.replace('_', ' ').capitalize(), after)
            return plan.summary()

    def _build(self, name, params, feet, dz):
        p, m = params or {}, self.config.motion
        if name == 'levantarse':
            if self.posture == 'INTERMEDIA':
                return self.planner.direct(feet, self.planner.neutral(0), 'terminar de levantarse')
            return self.planner.stand_up(feet)
        if name == 'agacharse':
            if self.posture == 'INTERMEDIA':
                _, radius, *_ = self.planner.stand_up_options()
                return self.planner.direct(feet, self.planner.floor_feet(radius), 'terminar de agacharse', 'PISO')
            return self.planner.sit_down(feet, dz)
        if name in ('subir', 'bajar'):
            step = float(p.get('mm', m.body_dz_increment_mm))
            if not 0 < step <= m.body_dz_limit_mm:
                raise ValueError('Incremento de altura inválido')
            target = dz + step if name == 'subir' else dz - step
            return self.planner.body_height(feet, dz, max(-m.body_dz_limit_mm, min(m.body_dz_limit_mm, target)))
        if name == 'bailar':
            return self.planner.dance(feet, dz, cycles=int(p.get('cycles', 2)))
        if name == 'saludar':
            leg = int(p.get('leg', 3)) - 1
            return self.planner.wave(feet, dz, leg if leg in FRONT_LEGS else FRONT_LEGS[0], int(p.get('repetitions', 3)))
        if name == 'girar':
            degrees = float(p.get('degrees', 0))
            if not 0 < abs(degrees) <= 180:
                raise ValueError('Grados de giro fuera de ±180')
            return self.planner.turn(feet, dz, degrees)
        if name == 'desplazar_peso':
            return self.planner.shift_weight(feet, dz, float(p.get('direction_deg', 0)), float(p.get('mm', 15)))
        if name == 'levantar_pata':
            return self.planner.lift_leg(feet, dz, int(p.get('leg', 1)) - 1)
        if name == 'recentrar':
            return self.planner.recenter(feet, dz)
        raise ValueError('Acción desconocida')

    def _stood_up(self):
        self.posture = 'DE_PIE'
        self.body_dz = 0.0

    def _sat_down(self):
        self.posture = 'PISO'
        self.body_dz = 0.0

    # --- ciclo de control -------------------------------------------------
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.last_tick = self.clock()
        self._thread = threading.Thread(target=self._run, name='hexavision-motion', daemon=True)
        self._watchdog = threading.Thread(target=self._watch, name='hexavision-motion-watchdog', daemon=True)
        self._thread.start()
        self._watchdog.start()

    def close(self):
        self._stop.set()
        for thread in (self._thread, self._watchdog):
            if thread:
                thread.join(2)
        self._background.shutdown(wait=False, cancel_futures=True)
        with self.lock:
            self.executor.clear()
            try:
                self.output.close()
            finally:
                if self.heartbeat:
                    self.heartbeat.close()

    def _run(self):
        period = 1 / self.config.motion.control_hz
        while not self._stop.is_set():
            begin = self.clock()
            try:
                hands = self.hand_source() if self.hand_source else None
                vision = self.vision_source() if self.vision_source else None
                with self.lock:
                    self.tick(begin, vision, hands)
            except Exception as exc:  # cualquier fallo: parada segura y registro
                with self.lock:
                    self.fault = f'{type(exc).__name__}: {exc}'
                    self.executor.clear()
                    self.block(f'Fallo del controlador: {self.fault}')
                    self.log(self.block_reason)
            self._stop.wait(max(.001, period - (self.clock() - begin)))

    def _watch(self):
        while not self._stop.wait(.1):
            if self.clock() - self.last_tick > .5 and not self.emergency:
                # No espera al lock: el ciclo puede estar bloqueado dentro de él.
                self.fault = 'Watchdog: ciclo de control bloqueado más de 500 ms'
                self.emergency = True
                self.armed = False
                self.state = State.BLOQUEADO
                self.block_reason = self.fault
                try:
                    cut = getattr(self.output, 'emergency_cut', None) or self.output.disable_all
                    cut()
                except Exception as exc:
                    self.fault += f'; corte falló: {exc}. Usa el corte físico LOAD'

    def tick(self, now, vision=None, hands=None):
        dt = now - self.last_tick
        self.jitter_ms = abs(dt - 1 / self.config.motion.control_hz) * 1000
        self.max_jitter_ms = max(self.max_jitter_ms, self.jitter_ms)
        self.last_tick = now
        direction = self.head['head_pan'] - 90
        self.sensor_data = self.sensors.read(now, direction, self.moving)
        u = self.sensor_data['ultrasonic']
        if now - self.head_still_since >= self.config.obstacle.head_settle_s:
            self.ultra.add(now, u['cm'], u['valid'], direction)
        else:
            self.ultra.reset(direction)
        critical = self.battery.update(now, self.sensor_data['batteries'])
        if self.heartbeat:
            self.heartbeat.beat(now, self.physical and not self.output.cut)
        if self.led_link:
            self.led_link.update(self, now)
        if self.emergency:
            return
        if self.physical and self.output.enabled and now - self._last_connection_check > .5:
            self._last_connection_check = now
            try:
                self.output.driver.check_connection()
            except Exception as exc:
                self.executor.clear()
                self.block(f'PCA9685: {exc}')
                self.stop_reason = self.block_reason
                self.log(self.block_reason)
                return
        # Lease y señal de la web.
        if self.owner and now >= self.owner_expires:
            self.owner = None
            if self.manual or self.state in (State.MANUAL, State.SIGUIENDO, State.EVITANDO):
                self.stop('Control expirado (sin renovación del cliente)')
        # 2. Batería.
        if self.battery.latched and self.state != State.BLOQUEADO:
            self._battery_shutdown(now)
        elif self.moving and not self.battery.valid(now) and not self.executor.stopping:
            self.stop('Lectura de batería inválida durante el movimiento')
        # 3. Inclinación.
        if tilt_exceeded(self.sensor_data.get('imu'), self.config.safety.tilt_limit_deg) and \
                self.state != State.BLOQUEADO:
            self.stop(f'Inclinación mayor que {self.config.safety.tilt_limit_deg:.0f}°')
            self.block('Inclinación excesiva')
        # 4. Obstáculo.
        if self.avoidance:
            self.avoidance.tick(now)
        elif self.manual and self.manual.get('seen') and self.moving and not self.executor.stopping:
            cm, reason = self.ultra.reading(now)
            if cm is not None and cm < self.config.obstacle.stop_cm:
                self.stop(f'Obstáculo a {cm:.0f} cm')
        # 6. Manual continuo: sin señal de la web en 500 ms → STOP.
        if self.manual and self.manual.get('hold') and not self.executor.stopping:
            if now > self.manual['deadline']:
                self.stop('Sin señal de la web durante 500 ms')
            elif self.executor.busy and self.executor.remaining(now) < .6:
                plan = self.cached_cycle(self.manual['angle'], self.direction_info(self.manual['angle'])['length'])
                if plan is not None:
                    self.executor.append(plan)
        # 7–8. Gestos y seguimiento.
        if self.gestures:
            self.gestures.tick(now, hands, vision)
        if self.follow:
            self.follow.tick(now, vision)
        self._advance(now)
        self._move_head(now, dt)

    def _battery_shutdown(self, now):
        battery = self.battery.latched
        self.stop(f'Batería {battery.upper()} bajo {self.config.battery.critical_v:.1f} V durante '
                  f'{self.config.battery.critical_seconds:.0f} s')
        self.block(f'Batería {battery.upper()} baja')
        if battery == 'ctrl' and self.config.battery.ctrl_source == 'usb':
            self.notice = 'CTRL baja: la Raspberry reporta bajo voltaje en USB-C; el robot se agacha y después apágala.'
        elif battery == 'ctrl':
            self.notice = 'CTRL baja: el robot se agacha; después apaga la Raspberry.'
        else:
            self.notice = f'LOAD baja: el robot se agacha y queda bloqueado hasta superar {self.config.battery.rearm_v:.1f} V.'
        self._pending_sit = True

    def _advance(self, now):
        if getattr(self, '_pending_sit', False) and not self.executor.busy:
            self._pending_sit = False
            if self.posture == 'DE_PIE':
                try:
                    plan = self.planner.sit_down(self.feet, self.body_dz, self.planner.speed_dps(.2))
                    self.executor.start(plan, now)
                    self.after_plan = self._sat_down
                    self.log('Agacharse despacio por batería baja')
                except MotionRejected as exc:
                    self.log(f'No se pudo agachar: {exc}')
        if self.executor.busy:
            self.battery.observe_motion(now)
            feet, finished = self.executor.tick(now)
            angles = self._validated(feet)
            self.feet, self.angles = feet, angles
            self.output.write(angles, self.config, now)
            if finished:
                self.battery.motion_finished()
                stopped = self.executor.stopping
                if self.after_plan and not stopped:
                    self.after_plan()
                elif self.after_plan in (self._stood_up, self._sat_down):
                    self.posture = 'INTERMEDIA'  # STOP a mitad de levantarse/agacharse
                self.after_plan = None
                self.body_dz = self._body_dz_from_feet()
                if self.state in (State.MANUAL, State.ACCION, State.EVITANDO, State.SIGUIENDO):
                    if not (self.follow and self.follow.active) and not (self.avoidance and self.avoidance.active):
                        self.state = State.INACTIVO if self.armed else State.DESARMADO
                self.manual = None
                self.current = None
                if self.notice and self.notice.startswith('CTRL baja') and self.posture == 'PISO':
                    self.notice = 'CTRL baja: robot agachado. Apaga la Raspberry ahora.'

    def _body_dz_from_feet(self):
        if self.posture != 'DE_PIE':
            return 0.0
        return round(self.config.motion.stand_z_mm - min(p[2] for p in self.feet), 3)

    def _validated(self, feet):
        angles = self.kin.inverse(feet)
        for name, value in angles.items():
            low, high = self.limits(name)
            if not low - .5 <= value <= high + .5:
                raise MotionRejected(f'{name} {value:.1f}° fuera de límites durante la ejecución')
        return angles

    def set_head(self, pan, tilt):
        for name, value in (('head_pan', pan), ('head_tilt', tilt)):
            if value is None:
                continue
            low, high = self.limits(name)
            self.head_target[name] = min(high, max(low, value))

    def _move_head(self, now, dt):
        step = self.config.motion.max_speed_dps * self.config.motion.speed_factor * max(0.0, min(dt, .1))
        changed = {}
        for name in HEAD_JOINTS:
            error = self.head_target[name] - self.head[name]
            if abs(error) > 1e-6:
                self.head[name] += max(-step, min(step, error))
                changed[name] = self.head[name]
        if changed:
            self.head_still_since = now
            if not self.physical or set(HEAD_JOINTS) <= self.output.enabled:
                self.output.write(changed, self.config, now)

    # --- telemetría ---------------------------------------------------------
    def snapshot(self):
        with self.lock:
            now = self.clock()
            cm, reason = self.ultra.reading(now)
            joints = []
            for name in LEG_JOINTS + HEAD_JOINTS:
                value = self.angles.get(name) if name in LEG_JOINTS else self.head[name]
                low, high = self.limits(name)
                near = value is not None and math.isfinite(low) and (value - low < 3 or high - value < 3)
                joints.append(dict(name=name, angle=None if value is None else round(value, 2),
                                   min=low if math.isfinite(low) else None, max=high if math.isfinite(high) else None,
                                   near_limit=bool(near)))
            data = dict(
                state=self.state, mode=self.mode_name, armed=self.armed, emergency=self.emergency,
                block_reason=self.block_reason, stop_reason=self.stop_reason, notice=self.notice,
                fault=self.fault, posture=self.posture, body_dz=self.body_dz,
                feet=[[round(v, 2) for v in p] for p in self.feet], joints=joints,
                head={k: round(v, 2) for k, v in self.head.items()},
                action=deepcopy(self.current), moving=self.moving, stopping=self.executor.stopping,
                segment=self.executor.segment.label if self.executor.segment else None,
                remaining_s=round(self.executor.remaining(now), 1),
                manual=deepcopy(self.manual) and {k: v for k, v in self.manual.items() if k != 'deadline'},
                battery=self.battery.snapshot(now), sensors_source=self.sensor_data.get('source'),
                imu=deepcopy(self.sensor_data.get('imu')),
                ultrasonic=dict(cm=cm, reason=reason, raw=deepcopy(self.sensor_data.get('ultrasonic'))),
                controller=dict(owned=bool(self.owner) and now < self.owner_expires,
                                owner_remaining_s=round(max(0.0, self.owner_expires - now), 2),
                                jitter_ms=round(self.jitter_ms, 2), max_jitter_ms=round(self.max_jitter_ms, 2),
                                hz=self.config.motion.control_hz),
                settings=dict(speed_factor=self.config.motion.speed_factor, step_mm=self.config.motion.step_mm,
                              lift_mm=self.config.motion.lift_mm, turn_per_cycle_deg=self.config.motion.turn_per_cycle_deg,
                              max_speed_dps=self.config.motion.max_speed_dps, body_turn=self.config.follow.body_turn),
                physical_blockers=physical_blockers(self.config), output=self.output.status(),
                directions={name: self.direction_info(angle) for name, angle in DIRECTIONS.items()},
                config_error=self.store.error, events=list(self.events)[-12:],
                leds=self.led_link.last_message if self.led_link else None)
            if self.follow:
                data['follow'] = self.follow.status(now)
            if self.gestures:
                data['gestures'] = self.gestures.status(now)
            if self.avoidance:
                data['avoidance'] = self.avoidance.status(now)
            return data
