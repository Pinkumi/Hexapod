import json
import math
import threading
import time
from pathlib import Path
import pytest
from app.robotics.drivers import MemoryBus
from app.commissioning.manager import ServoTestManager, SafetyChecklist
from app.commissioning.mapping import MappingStore
from app.commissioning.pca import SingleServoDriver, HardwareSession


class Clock:
    now=100.
    def __call__(self):return self.now


class Bus(MemoryBus):
    def read_byte(self,address):return 100


class Session:
    def __init__(self,bus):self.bus=bus;self.closed=False
    def close(self):self.closed=True


class Power:
    adc_config=None
    def __init__(self,clock):self.clock=clock;self.error=None
    def sample(self,bus=None):
        return dict(timestamp=self.clock(),throttled=0,error=self.error,voltage=None,minimum_v=None,adc_verified=False)


@pytest.fixture
def rig(tmp_path):
    clock=Clock();bus=Bus();sessions=[]
    def factory():
        s=Session(bus);sessions.append(s);return s
    power=Power(clock);m=ServoTestManager(tmp_path,factory,power,clock)
    m.owner_alive=lambda token:token=='operator'
    return m,bus,clock,power,sessions


def checklist(**updates):
    values=dict(servo_supply_v=5.5,servo_voltage_compatible=True,usb_ctrl_supply_checked=True,
        polarity_checked=True,common_ground_checked=True,unloaded_and_secured=True,free_travel=True,
        physical_cutoff_accessible=True,ctrl_power_on=True,load_power_checked=True)
    return SafetyChecklist(**(values|updates))


def configure(m,name='leg1_coxa'):
    m.update_mapping(name,dict(reference_angle=40,reference_us=1500,minimum=35,maximum=45,
                     mapping_checked=True,reference_checked=True))


def prepare(m):
    configure(m)
    return m.prepare('leg1_coxa',checklist(),'operator')['authorization_id']


def activate(m):
    nonce=prepare(m)
    m.activate(nonce,True,'operator')


def complete(m,clock):
    clock.now+=2
    m.last_power=m.power.sample()
    m.tick()


def test_constructor_diagnose_prepare_never_pwm(rig):
    m,b,c,p,s=rig
    assert not s and not b.writes
    assert m.status()['state']=='DISARMED'
    status=m.diagnose()
    assert status['diagnostics']['devices']['0x40']['responded']
    assert not b.writes
    nonce=prepare(m)
    assert nonce and m.status()['state']=='READY_FOR_CALIBRATION'
    assert m.status()['verified']==0 and not b.writes
    assert m.last_commanded is None


def test_first_reference_requires_specific_single_use_authorization(rig):
    m,b,c,p,s=rig;nonce=prepare(m)
    for n,confirmed,owner in [(nonce,False,'operator'),('bad',True,'operator'),(nonce,True,'other')]:
        with pytest.raises(ValueError):m.activate(n,confirmed,owner)
        assert not b.writes
    m.activate(nonce,True,'operator')
    assert m.last_commanded==40 and m.output_possible
    assert m.driver.active==(0x41,15)
    # Frecuencia real calculada con prescaler121, no un GPIO BCM.
    assert b.registers[0x41,0x44] | b.registers[0x41,0x45]<<8 == round(1500*25/122)
    assert all(a==0x41 for a,_,_ in b.writes)
    for channel in range(15):assert b.registers[0x41,9+channel*4]==16
    with pytest.raises(ValueError):m.activate(nonce,True,'operator')


def test_only_one_channel_limits_and_no_automatic_sequence(rig):
    m,b,c,p,s=rig;activate(m)
    with pytest.raises(ValueError):m.prepare('leg1_femur',checklist(),'operator')
    with pytest.raises(ValueError):m.move(3,'operator')
    with pytest.raises(ValueError):m.move(math.nan,'operator')
    m.move(1,'operator')
    with pytest.raises(ValueError):m.move(1,'operator')
    complete(m,c)
    assert m.last_commanded==41 and not m.pending
    count=len(b.writes);c.now+=.1;m.tick();assert len(b.writes)==count


def test_stop_cancels_without_cutting_pwm_and_disable_is_explicit(rig):
    m,b,c,p,s=rig;activate(m);m.move(2,'operator')
    c.now+=.1;m.tick();angle=m.last_commanded
    before=list(b.writes);m.stop();c.now+=1;m.tick()
    assert list(b.writes)==before and m.last_commanded==angle
    assert m.output_possible and not m.pending
    with pytest.raises(ValueError):m.move(1,'operator')
    with pytest.raises(ValueError):m.disable(False)
    m.disable(True)
    assert b.registers[0x41,0x45]==16 and not m.output_possible
    assert s[-1].closed


def test_expired_owner_and_watchdog_cancel(rig):
    m,b,c,p,s=rig;activate(m);m.move(1,'operator');m.owner_alive=lambda token:False
    before=list(b.writes);m.tick();assert list(b.writes)==before
    assert m.state=='STOPPED' and m.pending is None


def test_emergency_cannot_be_cleared_by_stop_or_prepare(rig):
    m,b,c,p,s=rig;activate(m);m.stop(True)
    m.stop();assert m.state=='EMERGENCY_STOP'
    with pytest.raises(ValueError):m.prepare('leg1_coxa',checklist(),'operator')
    with pytest.raises(ValueError):m.reset(True)
    m.disable(True);m.reset(True)
    assert m.state=='DISARMED' and not m.output_possible


def test_reference_and_electrical_checks_are_mandatory(rig):
    m,b,c,p,s=rig
    with pytest.raises(ValueError):m.prepare('leg1_coxa',checklist(),'operator')
    configure(m)
    with pytest.raises(ValueError):m.prepare('leg1_coxa',checklist(free_travel=False),'operator')
    with pytest.raises(ValueError):checklist(servo_supply_v=7.4)
    p.error='Undervoltage'
    with pytest.raises(ValueError):m.prepare('leg1_coxa',checklist(),'operator')
    assert not b.writes


def test_unknown_prior_pwm_must_not_be_overwritten(rig):
    m,b,c,p,s=rig;configure(m)
    b.registers[0x40,8]=100
    with pytest.raises(ValueError):m.prepare('leg1_coxa',checklist(),'operator')
    assert not b.writes


def test_mark_verified_requires_observed_both_directions(rig):
    m,b,c,p,s=rig;activate(m)
    with pytest.raises(ValueError):m.record_result(True,True,True,True,'declared but no steps')
    m.move(1,'operator');complete(m,c);m.move(-1,'operator');complete(m,c)
    assert m.status()['verified']==0
    with pytest.raises(ValueError):m.record_result(True,True,False,True,'not observed')
    m.record_result(True,True,True,True,'El operador vio ambos sentidos en canal esperado')
    assert m.status()['verified']==1
    restored=MappingStore(m.mapping.path)
    assert restored.servos['leg1_coxa'].physical_status=='VERIFICADO'
    records=[json.loads(x) for x in m.journal.read_text().splitlines()]
    record=next(x for x in records if x['event']=='OPERATOR_RESULT')['record']
    assert record['motions'][0]['power_before']['voltage'] is None
    assert record['motions'][0]['duration_s']>0
    assert 'measured_angle' not in record


def test_mapping_uniqueness_and_changes_invalidate_result(rig):
    m,b,c,p,s=rig
    with pytest.raises(ValueError):m.update_mapping('leg1_coxa',{'address':0x41,'channel':14})
    with pytest.raises(ValueError):m.update_mapping('leg1_coxa',{'physical_status':'VERIFICADO'})
    configure(m);m.mapping.servos['leg1_coxa'].physical_status='VERIFICADO';m.mapping.save()
    m.update_mapping('leg1_coxa',{'offset':.1})
    assert m.status()['verified']==0


def test_head_needs_specific_early_permission_and_slack(rig):
    m,b,c,p,s=rig;configure(m,'head_pan')
    with pytest.raises(ValueError):m.prepare('head_pan',checklist(),'operator')
    with pytest.raises(ValueError):m.prepare('head_pan',checklist(head_cable_slack=True),'operator')
    m.prepare('head_pan',checklist(head_cable_slack=True,head_out_of_order_authorized=True),'operator')
    assert not b.writes


def test_restart_never_replays_motion(rig):
    m,b,c,p,s=rig;activate(m);before=list(b.writes);m.close()
    assert list(b.writes)==before  # cerrar no corta señales de forma indiscriminada
    restarted=ServoTestManager(m.directory,m.session_factory,p,c)
    assert restarted.state=='DISARMED' and restarted.last_commanded is None and not restarted.output_possible
    assert restarted.mapping.servos['leg1_coxa'].physical_status=='SIN PROBAR'
    assert list(b.writes)==before


def test_fault_latches_and_never_auto_retries(rig):
    m,b,c,p,s=rig;activate(m);m.move(1,'operator')
    def fail(*args):raise OSError('I2C fallo de ensayo')
    b.write_i2c_block_data=fail
    with pytest.raises(OSError):m.tick()
    m._fault('I2C fallo de ensayo')
    assert m.state=='FAULT' and m.output_possible and not m.pending
    with pytest.raises(ValueError):m.move(-1,'operator')
    assert m.mapping.servos['leg1_coxa'].physical_status=='FALLÓ'


def test_power_age_blocks_steps(rig):
    m,b,c,p,s=rig;activate(m);c.now+=3
    with pytest.raises(ValueError):m.move(1,'operator')
    assert not m.pending


def test_api_rejects_unkeyed_first_pulse_and_cross_origin(rig,tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.commissioning import api
    m,b,c,p,s=rig
    monkeypatch.setattr(api,'manager',m)
    monkeypatch.setattr(api,'ROOT',tmp_path)
    (tmp_path/'config').mkdir();(tmp_path/'config/local.servo-test-key').write_text('k'*40)
    # No lifespan here: direct synchronous requests; fake bus only.
    client=TestClient(app)
    from app.robotics import api as sim
    from app.robotics.controller import RobotController
    robot=RobotController(tmp_path/'sim.json')
    monkeypatch.setattr(sim,'robot',robot)
    token=robot.claim()
    h={'X-Control-Token':token,'X-Servo-Key':'k'*40}
    assert client.get('/api/servo-tests/status').status_code==200
    assert client.post('/api/servo-tests/activate-reference',json={'authorization_id':'x','confirm_first_pulse':True}).status_code==403
    assert client.post('/api/servo-tests/diagnose',headers=h|{'Origin':'https://wrong.test'}).status_code==403
    assert client.post('/api/servo-tests/diagnose',headers=h).status_code==200
    assert not b.writes
    assert client.post('/api/servo-tests/move',headers=h,json={'delta':5}).status_code==422
    assert client.post('/api/servo-tests/prepare',headers=h,json={'servo':'leg1_coxa','checklist':checklist().model_dump()}).status_code==409
    assert not b.writes


def test_telemetry_does_not_wait_for_blocked_bus(rig):
    m,b,c,p,s=rig;locked=threading.Event();release=threading.Event()
    def occupy():
        with m.lock:
            locked.set();release.wait(2)
    thread=threading.Thread(target=occupy);thread.start();assert locked.wait(1)
    try:
        begin=time.monotonic();status=m.status()
        assert time.monotonic()-begin<.1 and status['controller_busy']
    finally:release.set();thread.join(1)


def test_watchdog_sets_abort_without_waiting_for_i2c(rig):
    m,b,c,p,s=rig;activate(m);m.last_tick=c.now-1
    t=threading.Thread(target=m._watchdog);t.start()
    try:
        assert m.abort.wait(1)
        before=list(b.writes);m.tick()
        assert m.state=='FAULT' and list(b.writes)==before
    finally:m.done.set();t.join(1)


def test_power_monitor_reports_real_bits_without_invented_adc(monkeypatch):
    from app.commissioning.power import PowerMonitor
    import subprocess
    def run(args,**kwargs):
        return subprocess.CompletedProcess(args,0,'throttled=0x10001\n' if args[0]=='vcgencmd' else 'Under-voltage detected!\n','')
    monkeypatch.setattr(subprocess,'run',run)
    data=PowerMonitor().sample()
    assert data['throttled']==0x10001 and data['error']
    assert data['voltage'] is None and data['minimum_v'] is None
    assert data['servo_rail_v'] is None and data['kernel_events']


def test_prepare_expiry_and_blocked_simulation(rig):
    m,b,c,p,s=rig;nonce=prepare(m);c.now+=61
    with pytest.raises(ValueError):m.activate(nonce,True,'operator')
    assert not b.writes
    m.stop();m.blocked_by_robot=lambda:True
    with pytest.raises(ValueError):m.prepare('leg1_coxa',checklist(),'operator')


def test_legacy_prepare_keeps_each_channel_full_off():
    from app.robotics.drivers import PCA9685
    b=Bus();p=PCA9685(b);p.prepare()
    assert not any(reg==0xFD and value==0 for _,reg,value in b.writes)
    assert all(b.registers[a,9+4*c]==16 for a in (0x40,0x41) for c in range(16))


def test_two_simultaneous_step_requests_do_not_queue(rig):
    m,b,c,p,s=rig;activate(m);barrier=threading.Barrier(3);results=[]
    def command():
        barrier.wait()
        try:m.move(1,'operator');results.append('accepted')
        except ValueError:results.append('rejected')
    threads=[threading.Thread(target=command) for _ in range(2)]
    for t in threads:t.start()
    barrier.wait()
    for t in threads:t.join(1)
    assert sorted(results)==['accepted','rejected']


def test_authorized_api_first_reference_fake_bus_only(rig,tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.commissioning import api
    from app.robotics import api as sim
    from app.robotics.controller import RobotController
    m,b,c,p,s=rig
    monkeypatch.setattr(api,'manager',m);monkeypatch.setattr(api,'ROOT',tmp_path)
    (tmp_path/'config').mkdir();(tmp_path/'config/local.servo-test-key').write_text('k'*40)
    robot=RobotController(tmp_path/'sim.json');monkeypatch.setattr(sim,'robot',robot)
    token=robot.claim();m.owner_alive=lambda t:t==token
    headers={'X-Control-Token':token,'X-Servo-Key':'k'*40}
    client=TestClient(app)
    fields=dict(reference_angle=40,reference_us=1500,minimum=35,maximum=45,mapping_checked=True,reference_checked=True)
    assert client.post('/api/servo-tests/mapping/leg1_coxa',headers=headers,json={'changes':fields}).status_code==200
    response=client.post('/api/servo-tests/prepare',headers=headers,json={'servo':'leg1_coxa','checklist':checklist().model_dump()})
    assert response.status_code==200 and not b.writes
    nonce=response.json()['authorization_id']
    assert 'authorization_id' not in client.get('/api/servo-tests/status').json()
    assert client.post('/api/servo-tests/activate-reference',headers=headers,json={'authorization_id':nonce,'confirm_first_pulse':False}).status_code==409
    assert not b.writes
    assert client.post('/api/servo-tests/activate-reference',headers=headers,json={'authorization_id':nonce,'confirm_first_pulse':True}).status_code==200
    assert b.writes and m.driver.active==(0x41,15)
    assert client.post('/api/servo-tests/stop').json()['output_may_hold']
    assert not client.post('/api/servo-tests/disable',headers=headers,json={'secured':True}).json()['output_may_hold']

@pytest.mark.parametrize('limits', [(89, 91), (45, 90), (45, 120)])
def test_channel_12_diagnostic_is_opt_in_and_scoped(rig, limits):
    m,b,*_=rig
    config=dict(reference_angle=90, reference_us=1500, minimum=limits[0], maximum=limits[1],
                mapping_checked=True, reference_checked=True)
    for name in ('leg2_coxa', 'leg2_femur'):
        m.update_mapping(name,config)
    with pytest.raises(ValueError,match='anteriores'):
        m.prepare('leg2_coxa',checklist(),'operator')
    authorized=checklist(channel_12_diagnostic=True)
    with pytest.raises(ValueError,match='reservado'):
        m.prepare('leg2_femur',authorized,'operator')
    assert m.prepare('leg2_coxa',authorized,'operator')['authorization_id']
    assert not b.writes
