"""Arbitraje y watchdog independientes de FastAPI e inferencia.
La fábrica web está deliberadamente limitada a MemoryBus durante commissioning.
"""
from collections import deque
from copy import deepcopy
from enum import StrEnum
from pathlib import Path
import math
import secrets
import threading
import time
from .drivers import MemoryBus, PCA9685, LEDs
from .servos import Calibration, ServoController, HeadController
from .kinematics import HexapodKinematics, Gait, smooth
from .gestures import GestureFilter
from .navigation import AutonomousNavigation


class RobotMode(StrEnum):
    DISARMED = 'DISARMED'
    IDLE = 'IDLE'
    MANUAL = 'MANUAL'
    GESTURE_CONTROL = 'GESTURE_CONTROL'
    AUTONOMOUS = 'AUTONOMOUS'
    GREETING = 'GREETING'
    CALIBRATION = 'CALIBRATION'
    FAULT = 'FAULT'
    EMERGENCY_STOP = 'EMERGENCY_STOP'


class RobotController:
    def __init__(self, path=None, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.RLock()
        self.calibration = Calibration(path or Path(__file__).resolve().parents[3]/'config/local.calibration.json')
        self.bus = MemoryBus()
        self.servos = ServoController(self.calibration, PCA9685(self.bus))
        self.head = HeadController(self.servos)
        self.kinematics = HexapodKinematics()
        self.gait = Gait(self.kinematics)
        self.navigation = AutonomousNavigation()
        self.gestures = GestureFilter()
        self.leds = LEDs()
        self.mode = RobotMode.DISARMED
        self.armed = self.emergency = False
        self.command = dict(direction='stop', speed=0.)
        self.owner = None
        self.owner_expires = self.deadline = 0
        self.selected = None
        self.events = deque(maxlen=60)
        self.settings = dict(gait='wave', height=25., step=10., lift=5., frequency=.15)
        self.sensors = dict(source='UNAVAILABLE', ultrasonic=None, imu=None, batteries=None)
        self.fixture = None
        self.phase = self.amplitude = 0.
        self.last_tick = self.clock()
        self.jitter_ms = 0.
        self.max_jitter_ms = 0.
        self.feet = self.kinematics.neutral()
        self.walk_angles = {}
        self.velocities = {}
        self.fault = None
        self.greeting_until = self.last_greeting = -100.
        self.external_blocker = lambda: False
        self.hand_source = None
        self.vision_source = None
        self.head_mode = "MANUAL"
        self.last_target_stamp = None
        self._stop = threading.Event()
        self._thread = None
        self._watchdog = None
        self.scan_index = 0

    def log(self, event):
        self.events.append(dict(time=self.clock(), message=event))

    def claim(self, token=None):
        now = self.clock()
        if self.owner and now < self.owner_expires and token != self.owner:
            raise ValueError('Otro cliente tiene el control')
        if not self.owner or now >= self.owner_expires:
            self.halt('Control adquirido; órdenes anteriores canceladas')
            self.owner = secrets.token_urlsafe(24)
        self.owner_expires = now+2
        return self.owner

    def check_owner(self, token):
        if not token or token != self.owner or self.clock() >= self.owner_expires:
            raise ValueError('Adquiere/renueva el control exclusivo')
        self.owner_expires = self.clock()+2

    def arm(self, token):
        self.check_owner(token)
        if self.external_blocker():
            raise ValueError("Prueba física activa/bloqueada: deshabilita y cierra Servo Test Center")
        if self.emergency or self.fault:
            raise ValueError('Resuelve y reinicia la parada/fallo antes de armar')
        self.armed, self.mode = True, RobotMode.IDLE
        self.log('Armado SIMULADO; salidas físicas bloqueadas')

    def halt(self, reason='STOP', emergency=False, disarm=False):
        self.command = dict(direction='stop', speed=0.)
        self.head_mode = 'MANUAL'
        self.deadline = 0
        self.servos.cancel(disable=emergency or disarm)
        self.greeting_until = -100
        if self.leds.state['effect'] == 'greeting':
            self.leds.set([0, 0, 0], 0, 'off')
        self.navigation.state = 'STOPPED'
        if emergency:
            self.emergency = True
            self.mode = RobotMode.EMERGENCY_STOP
        elif disarm and not self.emergency:
            self.mode = RobotMode.DISARMED
        elif self.mode not in (RobotMode.DISARMED, RobotMode.FAULT, RobotMode.EMERGENCY_STOP, RobotMode.CALIBRATION):
            self.mode = RobotMode.IDLE
        if emergency or disarm:
            self.armed = False
            self.amplitude = 0
            self.walk_angles.clear()
            self.velocities.clear()
        self.log(reason)

    def reset(self, token):
        self.check_owner(token)
        self.halt('Reinicio explícito: queda desarmado', disarm=True)
        self.emergency = False
        self.fault = None
        self.mode = RobotMode.DISARMED
        self.gestures = GestureFilter()

    def set_mode(self, mode, token):
        self.check_owner(token)
        if not self.armed or self.emergency or self.fault:
            raise ValueError('Requiere armado sin fallos')
        if mode not in ('IDLE', 'MANUAL', 'GESTURE_CONTROL', 'AUTONOMOUS', 'CALIBRATION'):
            raise ValueError('Modo no seleccionable')
        if self.amplitude > .001 or self.walk_angles or self.servos.pending:
            raise ValueError('Detén y espera la transición antes de cambiar de modo')
        self.halt('Cambio de modo')
        self.mode = RobotMode(mode)
        self.gestures = GestureFilter()
        self.navigation.sectors.clear()
        self.walk_angles.clear()
        self.velocities.clear()

    def send(self, direction, speed, token):
        self.check_owner(token)
        if direction == 'stop':
            self.halt()
            return
        if not self.armed or self.mode != RobotMode.MANUAL or self.emergency:
            raise ValueError('Requiere MANUAL armado')
        if not self.calibration.legs_ready():
            raise ValueError('Identifica y calibra los 18 servos de patas (simulación)')
        self.command = dict(direction=direction, speed=min(speed, .3))
        self.deadline = self.clock()+.6

    def calibrate(self, name, changes, token):
        self.check_owner(token)
        if self.mode != RobotMode.CALIBRATION or not self.armed or self.servos.pending:
            raise ValueError('Selecciona CALIBRATION y espera fin del movimiento')
        self.calibration.update(name, changes)
        if self.selected and self.selected != name:
            self.servos.disable(self.selected)
        self.selected = name

    def step_servo(self, name, delta, token):
        self.check_owner(token)
        if self.mode != RobotMode.CALIBRATION or not self.armed or self.emergency:
            raise ValueError('Requiere CALIBRATION armada')
        if not math.isfinite(delta) or abs(delta) > 2:
            raise ValueError('Paso máximo 2 grados')
        if self.selected != name:
            if self.selected:
                self.servos.disable(self.selected)
            self.selected = name
        s = self.calibration.servos[name]
        if not s.identified:
            raise ValueError('Identifica el canal primero')
        start = s.last_commanded if s.last_commanded is not None else s.neutral
        self.servos.move({name: start+delta}, self.clock())

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        with self.lock:
            self.halt('Inicio seguro', disarm=True)
            self.owner = None
            self.fixture = None
            self.sensors = dict(source='UNAVAILABLE', ultrasonic=None, imu=None, batteries=None)
            self._stop.clear()
            self.last_tick = self.clock()
        self._thread = threading.Thread(target=self._run, name='hexavision-control', daemon=True)
        self._watchdog = threading.Thread(target=self._watch, name='hexavision-watchdog', daemon=True)
        self._thread.start()
        self._watchdog.start()

    def close(self):
        self._stop.set()
        for thread in (self._thread, self._watchdog):
            if thread:
                thread.join(2)
        with self.lock:
            self.halt('Apagado', disarm=True)

    def _watch(self):
        while not self._stop.wait(.1):
            # No espera al lock de control para detectar un ciclo bloqueado.
            if self.clock()-self.last_tick > .5:
                self.emergency = True
                self.armed = False
                self.fault = 'Watchdog: ciclo de control bloqueado'
                self.mode = RobotMode.EMERGENCY_STOP
                # En esta versión solo hay MemoryBus. Un corte físico externo sigue siendo necesario.

    def _run(self):
        while not self._stop.is_set():
            start = self.clock()
            try:
                h = self.hand_source() if self.hand_source else None
                with self.lock:
                    self.tick(start, h)
                    self.update_head(start)
            except Exception as exc:
                with self.lock:
                    self.halt('Fallo de control: '+str(exc), disarm=True)
                    self.fault = str(exc)
                    self.mode = RobotMode.FAULT if not self.emergency else RobotMode.EMERGENCY_STOP
            self._stop.wait(max(.001, .05-(self.clock()-start)))

    def set_fixture(self, fixture, token):
        self.check_owner(token)
        if self.mode != RobotMode.DISARMED:
            raise ValueError('Inyecta escenarios solamente desarmado')
        self.fixture = fixture
        self.sensors = dict(source='UNAVAILABLE', ultrasonic=None, imu=None, batteries=None)
        self.navigation.sectors.clear()

    def safe_sensors(self, now):
        s = self.sensors
        imu, battery = s['imu'], s['batteries']
        if not imu or not battery or now-imu['timestamp'] > .5 or now-battery['timestamp'] > 2:
            return False, 'IMU/batería sin lectura fiable'
        if abs(imu['roll']) > 15 or abs(imu['pitch']) > 15 or imu.get('abrupt'):
            return False, 'Inclinación o aceleración peligrosa'
        if not battery['valid'] or battery.get('low') or battery.get('sag'):
            return False, 'Alimentación no válida/baja/caída de tensión'
        return True, None

    def tick(self, now, hand_status=None):
        dt = max(.001, min(.1, now-self.last_tick))
        self.jitter_ms = abs(now-self.last_tick-.05)*1000
        self.max_jitter_ms = max(self.max_jitter_ms, self.jitter_ms)
        self.last_tick = now
        if self.fixture:
            # Datos exclusivamente de ensayo, renovados por este reloj, nunca etiquetados reales.
            f = self.fixture
            self.sensors = dict(source='SIMULATED',
                ultrasonic=dict(cm=f['distance_cm'], status='VALID' if f['distance_cm'] is not None else 'UNKNOWN',
                                timestamp=now, pan=f.get('pan', 0)),
                imu=dict(roll=f['roll'], pitch=f['pitch'], abrupt=False, timestamp=now),
                batteries=dict(valid=not f['battery_fault'], low=f['battery_fault'], timestamp=now,
                               voltages=None, note='Estado inyectado; sin voltaje medido'))
        self.navigation.observe(self.sensors['ultrasonic'], now)
        if self.emergency or self.fault:
            self.servos.cancel(disable=True)
            self.command = dict(direction='stop', speed=0.)
            self.amplitude = 0
            return
        if self.owner and now >= self.owner_expires:
            self.halt('Control expirado')
            self.owner = None
        if self.command['direction'] != 'stop' and now >= self.deadline:
            self.halt('Watchdog: orden de marcha caducada')
        if hand_status and hand_status.get('enabled') and hand_status.get('age_seconds') is not None and hand_status['age_seconds'] < .6:
            labels = set()
            for hand in hand_status.get('hands', []):
                labels.update(hand.get('gestures', []))
            self.gestures.update(labels, hand_status['frame_timestamp'])
        else:
            self.gestures.update(set(), now)
        gesture = self.gestures.value(now)
        stable, reason = self.safe_sensors(now)
        moving = self.command['direction'] != 'stop'
        if (moving or self.mode in (RobotMode.AUTONOMOUS, RobotMode.GESTURE_CONTROL, RobotMode.GREETING)) and not stable:
            self.halt(reason)
        elif self.mode in (RobotMode.GESTURE_CONTROL, RobotMode.AUTONOMOUS, RobotMode.GREETING) and gesture == 'FIST':
            self.halt('Puño: STOP visual')
        elif self.mode == RobotMode.GESTURE_CONTROL:
            if gesture == 'OPEN_PALM':
                self.command = dict(direction='stop', speed=0.)
                if self.amplitude < .001 and now-self.last_greeting > 8:
                    self.mode = RobotMode.GREETING
                    self.last_greeting = now
                    self.greeting_until = now+2
                    self.leds.set([0, 180, 120], .05, 'greeting')
                    self.log('Saludo simulado: sin levantar pata; soporte físico no verificado')
            elif gesture == 'OK' and self.calibration.legs_ready():
                self.command = dict(direction='forward', speed=.1)
                self.deadline = now+.4
            else:
                self.command = dict(direction='stop', speed=0.)
        elif self.mode == RobotMode.GREETING:
            if now >= self.greeting_until:
                self.leds.set([0, 0, 0], 0, 'off')
                self.mode = RobotMode.IDLE
            elif not self.servos.pending:
                try:
                    pan = self.calibration.servos['head_pan'].neutral
                    tilt = self.calibration.servos['head_tilt'].neutral
                    self.head.move(pan, tilt+(2 if now-self.last_greeting < 1 else 0), now)
                except ValueError:
                    pass  # LED solamente si cabeza sin calibrar
        elif self.mode == RobotMode.AUTONOMOUS and self.calibration.legs_ready():
            direction, speed = self.navigation.decide(now, stable)
            self.command = dict(direction=direction, speed=speed)
            self.deadline = now+.4
            if self.navigation.state == 'SCAN_REQUIRED' and not self.servos.pending:
                center = self.calibration.servos['head_pan'].neutral
                try:
                    self.head.move(center+(-30, 0, 30)[self.scan_index % 3],
                                   self.calibration.servos['head_tilt'].neutral, now)
                    self.scan_index += 1
                except ValueError:
                    pass
        ultrasonic = self.sensors['ultrasonic']
        if self.command['direction'] in ('forward', 'turn_left', 'turn_right', 'left', 'right', 'back'):
            valid = ultrasonic and ultrasonic['status'] == 'VALID' and ultrasonic['cm'] is not None and now-ultrasonic['timestamp'] < .5
            if not valid or abs(ultrasonic['pan']) > 10 or ultrasonic['cm'] <= self.navigation.stop_cm:
                self.halt('Obstáculo o distancia frontal desconocida')
        target = self.command['speed'] if self.command['direction'] != 'stop' else 0
        self.amplitude += max(-dt*.5, min(dt*.5, target-self.amplitude))
        if self.amplitude > .001 and self.armed:
            self.phase = (self.phase+dt*self.settings['frequency']) % 1
            direction = self.command['direction'] if target else getattr(self, '_last_direction', 'forward')
            self._last_direction = direction
            vector = {'forward': (0, 1), 'back': (0, -1), 'left': (-1, 0), 'right': (1, 0)}.get(direction, (0, 0))
            turn = .4 if direction == 'turn_left' else -.4 if direction == 'turn_right' else 0
            self.feet = self.gait.feet(self.phase, self.settings['gait'], self.settings['height'],
                self.settings['step']*self.amplitude/.3, self.settings['lift']*self.amplitude/.3, vector, turn)
            self.walk_angles = self.kinematics.servo_angles(self.feet, self.calibration)
        elif self.walk_angles:
            self.feet = self.kinematics.neutral(self.settings['height'])
            self.walk_angles = self.kinematics.servo_angles(self.feet, self.calibration)
        # Limitador de velocidad/aceleración independiente del ritmo de visión.
        if self.walk_angles and self.armed:
            if not self.servos.pwm.ready:
                self.servos.pwm.prepare()
            done = True
            for name, target_angle in self.walk_angles.items():
                s = self.calibration.servos[name]
                current = s.last_commanded if s.last_commanded is not None else s.neutral
                error = target_angle-current
                desired = math.copysign(min(s.max_velocity, math.sqrt(2*s.max_acceleration*abs(error)), abs(error)/dt), error)
                velocity = self.velocities.get(name, 0.)
                velocity += max(-s.max_acceleration*dt, min(s.max_acceleration*dt, desired-velocity))
                angle = current+velocity*dt
                self.servos.pwm.pulse(s.logical, s.pulse(angle))
                s.last_commanded = angle
                self.servos.enabled.add(name)
                self.velocities[name] = velocity
                done &= abs(error) < .05 and abs(velocity) < .1
            if done and self.amplitude <= .001:
                self.walk_angles.clear()
                self.velocities.clear()
        self.servos.tick(now)

    def update_head(self, now):
        if not self.armed or self.emergency or self.fault or not self.owner or now >= self.owner_expires:
            return
        if self.mode not in (RobotMode.IDLE, RobotMode.MANUAL) or self.amplitude > .001 or self.servos.pending:
            return
        if self.head_mode == 'SCAN':
            pan = self.calibration.servos['head_pan']
            tilt = self.calibration.servos['head_tilt']
            target = (pan.minimum+5, pan.neutral, pan.maximum-5)[self.scan_index % 3]
            self.head.move(target, tilt.neutral, now)
            self.scan_index += 1
        elif self.head_mode == 'TRACK' and self.vision_source:
            v = self.vision_source()
            h = v.get('head_target', {})
            age = v.get('age_seconds')
            if v.get('enabled') and age is not None and age < 1.8 and h.get('state') == 'TRACKING' and h.get('center'):
                x, y = h['center']['x']/v['frame_size'][0], h['center']['y']/v['frame_size'][1]
                self.head.track(x, y, now)

    def snapshot(self):
        with self.lock:
            return deepcopy(dict(mode=self.mode, armed=self.armed, emergency_stop=self.emergency,
                command=self.command, hardware='SIMULATED', physical_outputs_locked=True,
                physical_lock_reason='Auditoría eléctrica, calibración y autorización de puesta en marcha pendientes',
                controller=dict(owned=self.owner is not None and self.clock()<self.owner_expires,
                                owner_remaining_s=max(0, self.owner_expires-self.clock()),
                                command_remaining_s=max(0, self.deadline-self.clock()),
                                jitter_ms=round(self.jitter_ms, 2), max_jitter_ms=round(self.max_jitter_ms, 2)),
                sensors=dict(self.sensors, ultrasonic_cm=(self.sensors['ultrasonic'] or {}).get('cm'), battery_v=None),
                calibration=self.calibration.state(), selected_servo=self.selected, fault=self.fault,
                motion=dict(settings=self.settings, feet=self.feet, amplitude=self.amplitude,
                            positions='COMMANDED_NOT_MEASURED', stable=self.safe_sensors(self.clock())[0]),
                head_mode=self.head_mode, gesture=self.gestures.value(self.clock()), radar=self.navigation.status(), leds=self.leds.state,
                events=list(self.events)[-10:]))
