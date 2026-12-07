import math
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from app.robotics.drivers import MemoryBus, PCA9685, channel_address, diagnose, MPU6050, ADS7830, Ultrasonic, LEDs
from app.robotics.servos import Calibration, Servo, Trajectory, LEG_CHANNELS, HeadController, ServoController
from app.robotics.kinematics import HexapodKinematics, Gait
from app.robotics.gestures import GestureFilter, candidates
from app.robotics.navigation import AutonomousNavigation
from app.robotics.controller import RobotController


class Clock:
    now = 10.
    def __call__(self): return self.now


@pytest.fixture
def controller(tmp_path):
    clock = Clock()
    r = RobotController(tmp_path/'cal.json', clock)
    return r, clock


def ready(r):
    for s in r.calibration.servos.values():
        s.identified = s.calibrated = True
    token = r.claim(r.owner)
    r.set_fixture(dict(distance_cm=100, roll=0, pitch=0, battery_fault=False), token)
    r.arm(token)
    return token


def test_mapping_constructor_and_disable():
    assert len({x for row in LEG_CHANNELS for x in row} | {0, 1}) == 20
    assert channel_address(0) == (0x41, 0)
    assert channel_address(15) == (0x41, 15)
    assert channel_address(16) == (0x40, 0)
    assert channel_address(31) == (0x40, 15)
    for n in (-1, 32, 1.5):
        with pytest.raises(ValueError): channel_address(n)
    bus = MemoryBus(); pwm = PCA9685(bus)
    assert not bus.writes
    with pytest.raises(RuntimeError): pwm.pulse(0, 1500)
    pwm.prepare(); pwm.pulse(31, 1500)
    ticks = bus.registers[0x40, 0x44] | bus.registers[0x40, 0x45] << 8
    assert ticks == round(1500*4096/20000)
    pwm.disable(31)
    assert bus.registers[0x40, 0x45] == 16
    pwm.disable_all()
    assert not pwm.ready


def test_diagnostic_no_pwm_writes():
    class Bus(MemoryBus):
        def read_byte(self, a): return 12
    bus=Bus();bus.registers[0x68,0x75]=0x68
    result=diagnose(bus)
    assert result['0x68']['identity_verified']
    assert not result['0x40']['identity_verified']
    assert not bus.writes


def test_calibration_persistence_and_limits(tmp_path):
    path=tmp_path/'cal.json';c=Calibration(path)
    c.update('leg1_coxa',dict(identified=True,calibrated=True,neutral=91,offset=2,inverted=True))
    restored=Calibration(path)
    assert restored.servos['leg1_coxa'].neutral==91
    assert restored.servos['leg1_coxa'].last_commanded is None
    assert not restored.legs_ready()
    with pytest.raises(ValueError): c.update('leg1_coxa',dict(minimum=100))
    with pytest.raises(ValueError): c.update('leg1_coxa',dict(offset=math.nan))
    with pytest.raises(ValueError): c.servos['leg1_coxa'].pulse(20)
    path.write_text('{')
    assert Calibration(path).error


def test_trajectory_velocity_acceleration_cancel(tmp_path):
    servo=Servo('test',0)
    path=Trajectory(servo,90,110,0)
    dt=.001; angles=[path.at(i*dt)[0] for i in range(math.ceil(path.duration/dt)+1)]
    velocity=[(b-a)/dt for a,b in zip(angles,angles[1:])]
    acceleration=[(b-a)/dt for a,b in zip(velocity,velocity[1:])]
    assert max(map(abs,velocity))<=servo.max_velocity+.01
    assert max(map(abs,acceleration))<=servo.max_acceleration+.1
    c=Calibration(tmp_path/'cal.json');bus=MemoryBus();control=ServoController(c,PCA9685(bus))
    control.move({'head_pan':91},0);control.tick(.1)
    control.cancel(disable=True);before=list(bus.writes);control.tick(5)
    assert list(bus.writes)==before


@pytest.mark.parametrize('point', [(140,0,-39),(120,15,-60),(130,-20,-30)])
def test_inverse_forward(point):
    k=HexapodKinematics()
    assert k.forward(*k.inverse(*point))==pytest.approx(point)
    with pytest.raises(ValueError): k.inverse(500,0,0)


@pytest.mark.parametrize('kind', ['tripod','ripple','wave'])
def test_gaits_reachable_continuous(kind):
    k=HexapodKinematics();g=Gait(k)
    for n in range(120):
        feet=g.feet(n/120,kind)
        assert len(k.solve(feet))==6
    before=g.feet(1-1e-7,kind);after=g.feet(0,kind)
    for a,b in zip(before,after): assert a==pytest.approx(b,abs=1e-3)
    assert len(k.solve(k.neutral(),roll=3,pitch=3,yaw=2))==6


def test_head_limits_and_calibration(tmp_path):
    c=Calibration(tmp_path/'c.json');control=ServoController(c,PCA9685(MemoryBus()));head=HeadController(control)
    with pytest.raises(ValueError):head.move(90,90,0)
    for s in c.servos.values():s.calibrated=True
    with pytest.raises(ValueError):head.move(150,90,0)
    head.move(92,91,0)
    assert set(control.pending)=={'head_pan','head_tilt'}


def test_ultrasonic_unknown_and_sector_separation():
    u=Ultrasonic()
    for x in [None,float('nan'),300]: assert u.process(x,1)['cm'] is None
    assert u.process(None,2)['status']=='NO_RESPONSE'
    assert u.process(80,3,0)['cm']==80
    assert u.process(20,3.1,30)['cm']==20
    with pytest.raises(RuntimeError):Ultrasonic.open()


def test_ultrasonic_does_not_reuse_an_echo_as_a_new_measurement():
    class EchoSensor:
        latest_echo = (1, 80)

    sensor = EchoSensor()
    ultrasonic = Ultrasonic(sensor)
    assert ultrasonic.read(1.1)['timestamp'] == 1
    assert ultrasonic.read(1.2)['timestamp'] == 1
    assert len(ultrasonic.samples) == 1
    sensor.latest_echo = (1.3, None)
    assert ultrasonic.read(1.3)['cm'] is None
    assert ultrasonic.read(1.4)['status'] == 'UNKNOWN'
    assert ultrasonic.failures == 1
    sensor.latest_echo = (1.5, 40)
    assert ultrasonic.read(1.5)['cm'] == 40
    assert ultrasonic.read(2.1)['cm'] is None


def test_imu_and_adc():
    imu=MPU6050(MemoryBus())
    assert imu.process([0,0,1],[0,0,0],1)['roll']==0
    assert imu.process([0,0,1],[0,0,0],1.05)['yaw'] is None
    samples=[([0,0,1],[.2,.1,0])]*50
    imu.calibrate(samples)
    assert imu.gyro_offset==pytest.approx([.2,.1,0])
    with pytest.raises(ValueError): imu.calibrate([([.5,0,1],[0,0,0])]*50)
    class ADCBus:
        def write_byte(self,a,c):self.command=c
        def read_byte(self,a):return 128
    bus=ADCBus();adc=ADS7830(bus)
    assert adc.read(4)['voltage'] is None and bus.command==0xA4
    adc.full_scale_v=15
    assert adc.read(0)['voltage']==pytest.approx(128/255*15)


def test_led_payload():
    class SPI:
        def xfer2(self,data,speed):self.data,self.speed=data,speed
    spi=SPI();led=LEDs(2,spi=spi)
    led.set([255,0,0],.05)
    assert spi.speed==6400000 and len(spi.data)==80+7*3*8+80
    assert LEDs().set([0,0,0])['hardware']=='SIMULATED'


def test_temporal_ambiguity_and_loss():
    f=GestureFilter()
    assert f.update({'OK'},0) is None
    assert f.value(.7) is None
    for i in range(5): assert f.update({'OK','OPEN_PALM'},1+i*.2) is None
    for i in range(5):f.update({'OK'},3+i*.2)
    assert f.value(3.9)=='OK'
    assert f.value(4.5) is None
    f.update({'OK','OPEN_PALM','FIST'},5)
    assert f.update({'OK','OPEN_PALM','FIST'},5.2)=='FIST'
    assert candidates([],1)==set()


def test_single_owner_and_emergency(controller):
    r,clock=controller;token=r.claim()
    assert not r.bus.writes
    with pytest.raises(ValueError):r.claim('other')
    r.arm(token);r.halt('test',emergency=True)
    with pytest.raises(ValueError):r.set_mode('IDLE',token)
    r.halt(disarm=True)
    assert r.mode=='EMERGENCY_STOP'
    r.reset(token)
    assert not r.armed and r.mode=='DISARMED'


def test_command_expiration_obstacle_and_calibration_gate(controller):
    r,clock=controller;token=r.claim();r.arm(token);r.set_mode('MANUAL',token)
    with pytest.raises(ValueError):r.send('forward',.1,token)
    r.halt(disarm=True);ready(r);r.set_mode('MANUAL',token);r.send('forward',.1,token)
    clock.now+=.05;r.tick(clock.now)
    assert r.command['direction']=='forward'
    clock.now+=.65;r.tick(clock.now)
    assert r.command['direction']=='stop'
    for _ in range(80):clock.now+=.05;r.tick(clock.now)
    assert r.amplitude<.001
    token=r.claim(token);r.set_mode('MANUAL',token);r.send('forward',.1,token)
    r.fixture['distance_cm']=None
    clock.now+=.05;r.tick(clock.now)
    assert r.command['direction']=='stop'


def test_navigation_never_treats_unknown_as_clear():
    nav=AutonomousNavigation()
    assert nav.decide(1,True)[0]=='stop'
    nav.observe(dict(status='VALID',cm=100,pan=0,timestamp=1),1)
    assert nav.decide(1,True)[0]=='forward'
    assert nav.decide(2,True)[0]=='stop'
    nav.observe(dict(status='VALID',cm=10,pan=0,timestamp=2),2)
    nav.observe(dict(status='VALID',cm=100,pan=30,timestamp=2),2)
    assert nav.decide(2,True)[0]=='stop'
    assert nav.suggested==30


def test_gesture_single_false_ok_never_moves(controller):
    r,c=controller;t=ready(r);r.set_mode('GESTURE_CONTROL',t)
    c.now+=.05
    r.tick(c.now,dict(enabled=True,age_seconds=0,frame_timestamp=c.now,hands=[dict(gestures=['OK'])]))
    assert r.command['direction']=='stop'
    c.now+=.7;r.tick(c.now)
    assert r.command['direction']=='stop'


def test_api_websocket_and_physical_lock(tmp_path,monkeypatch):
    from app.main import app
    from app.robotics import api
    import app.main as main
    r=RobotController(tmp_path/'c.json')
    monkeypatch.setattr(api,'robot',r);monkeypatch.setattr(main,'robot',r)
    with TestClient(app) as client:
        assert not r.bus.writes
        assert client.post('/api/hardware/enable').status_code==423
        assert client.post('/api/robot/arm').status_code==409
        token=client.post('/api/control/claim',json={}).json()['token']
        headers={'X-Control-Token':token}
        assert client.post('/api/robot/arm',headers=headers).status_code==200
        assert client.post('/api/control/claim',json={}).status_code==409
        assert client.post('/api/robot/mode',headers=headers,json={'mode':'CALIBRATION'}).status_code==200
        assert client.post('/api/calibration/head_pan',headers=headers,json={'identified':True}).status_code==200
        assert client.post('/api/calibration/head_pan/step',headers=headers,json={'delta':20}).status_code==422
        assert client.post('/api/calibration/head_pan/step',headers=headers,json={'delta':1}).status_code==200
        assert client.post('/api/robot/stop').status_code==200
        assert client.post('/api/robot/mode',headers=headers,json={'mode':'IDLE'}).status_code==409
        with client.websocket_connect('/ws/telemetry') as ws:
            assert ws.receive_json()['physical_outputs_locked']
        with client.websocket_connect('/ws/control') as ws:
            ws.send_json({'type':'stop'})
            assert ws.receive_json()['state']['emergency_stop']
        assert client.get('/api/hardware/status').json()['detected_devices'] is None
        assert len(client.get('/api/calibration').json()['servos'])==20
        schema=client.get('/openapi.json').json()['paths']
        assert all(path in schema for path in ('/api/camera/status','/api/head','/api/calibration','/api/robot/halt'))


def test_battery_unconfigured_low_and_sag():
    from app.robotics.sensors import BatteryMonitor
    b=BatteryMonitor()
    def readings(v):return {k:dict(valid=True,voltage=v) for k in ('input_0','input_4')}
    assert not b.process(readings(7.4),1)['valid']
    b=BatteryMonitor(6.5,8.5,.5)  # solo parámetros de prueba, no configuración física
    assert b.process(readings(7.4),1)['valid']
    assert b.process(readings(6.4),1.2)['low']
    assert b.process(readings(5.8),1.4)['sag']
    assert b.process(readings(8.9),2)['valid'] is False


def test_greeting_geometric_preview_only():
    from app.robotics.stability import greeting_preview,support_margin
    k=HexapodKinematics();result=greeting_preview(k)
    assert result['estimated_support_margin_mm']>25
    assert result['physical_execution_allowed'] is False
    assert result['frames'][0]==result['frames'][-1]
    assert support_margin(k.neutral(),0,center=(1000,1000))<0


def test_control_continuous_gait_and_stop(controller):
    r,c=controller;t=ready(r);r.set_mode('MANUAL',t)
    for i in range(160):
        c.now+=.05;r.claim(t);r.send('forward',.1,t);r.tick(c.now)
    assert r.amplitude==pytest.approx(.1)
    assert len(r.walk_angles)==18
    r.halt('test')
    for i in range(240):
        c.now+=.05;r.claim(t);r.tick(c.now)
    assert not r.walk_angles
    assert all(s.minimum<=s.last_commanded<=s.maximum for s in r.calibration.servos.values() if s.leg)


def test_head_scan_owned_and_calibrated(controller):
    r,c=controller;t=ready(r);r.head_mode='SCAN';r.update_head(c.now)
    assert 'head_pan' in r.servos.pending
    r.halt('stop');r.update_head(c.now)
    assert not r.servos.pending


def test_sensor_failure_does_not_kill_worker():
    import time
    from app.robotics.sensors import SensorService
    class BadIMU:
        def read(self, now): raise OSError('I2C test fault')
    service=SensorService(imu=BadIMU());service.start()
    try:
        deadline=time.monotonic()+1
        while not service.snapshot()['errors'] and time.monotonic()<deadline:time.sleep(.01)
        assert service.snapshot()['imu'] is None
        assert 'imu' in service.snapshot()['errors']
        assert service._thread.is_alive()
    finally:service.close()


def test_runtime_watchdog_latches(controller):
    import threading,time
    r,c=controller;r.last_tick=c.now-1
    thread=threading.Thread(target=r._watch);thread.start()
    try:
        deadline=time.monotonic()+1
        while not r.emergency and time.monotonic()<deadline:time.sleep(.01)
        assert r.emergency and not r.armed
    finally:r._stop.set();thread.join(1)


def test_landmark_rules_ok_palm_fist():
    points=[dict(x=0.,y=0.,z=0.) for _ in range(21)]
    for mcp,pip,tip,x in ((5,6,8,-.4),(9,10,12,-.15),(13,14,16,.15),(17,18,20,.4)):
        points[mcp]=dict(x=x,y=.4,z=0.)
        points[pip]=dict(x=x,y=.8,z=0.)
        points[tip]=dict(x=x,y=1.4,z=0.)
    points[4]=dict(x=-1.,y=.5,z=0.)
    assert candidates(points,.95,True)=={'OPEN_PALM'}
    assert candidates(points,.95,False)==set()
    points[8]=dict(x=-.4,y=.6,z=0.);points[4]=dict(points[8])
    assert candidates(points,.95,True)=={'OK'}
    assert candidates(points,.5,True)==set()
    for tip in (8,12,16,20):points[tip]['y']=.4
    points[4]=dict(x=-.2,y=.4,z=0.)
    assert candidates(points,.95,True)=={'FIST'}
