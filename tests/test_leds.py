"""LEDs de estado: animaciones, prioridad, destellos y servicio, con LEDs falsos."""
import importlib.util
import json

import pytest

from app.leds.link import LedLink, choose
from app.leds.patterns import AMBER, N, ORANGE, PATTERNS, render
from app.motion.config import ConfigStore
from app.motion.controller import MotionController, State
from app.robotics.drivers import LEDs


@pytest.mark.parametrize('name', list(PATTERNS))
def test_every_pattern_gives_seven_valid_colors(name):
    for k in range(60):
        pixels = render(name, k * .037)
        assert len(pixels) == N and all(len(p) == 3 and all(0 <= v <= 255 for v in p) for p in pixels)


def test_comet_rotates_in_both_directions():
    def head(t, d):
        pixels = render('manual', t, d)
        return max(range(N), key=lambda i: sum(pixels[i]))
    forward = [head(.05 + k * .2, 1) for k in range(5)]
    backward = [head(.05 + k * .2, -1) for k in range(5)]
    assert len(set(forward)) >= 4 and forward != backward
    assert (forward[1] - forward[0]) % N == (backward[0] - backward[1]) % N   # sentidos opuestos


def test_disarmed_is_dim_white_and_fades():
    levels = [render('desarmado', k * .25)[0] for k in range(20)]
    assert all(p[0] == p[1] == p[2] for p in levels)          # blanco
    assert max(p[0] for p in levels) <= 90                    # tenue
    assert len({p[0] for p in levels}) > 5                    # sube y baja


def test_red_only_for_problems():
    alarms = {'emergencia', 'bateria_critica', 'bloqueado', 'saludo'}
    for name in set(PATTERNS) - alarms:
        for k in range(40):
            for r, g, b in render(name, k * .05):
                assert not (r > 0 and g == 0 and b == 0), name


def test_battery_warning_and_flashes():
    assert render('inactivo', .1, warn=True)[N - 1] == ORANGE
    assert render('bloqueado', .1, warn=True)[N - 1] != ORANGE
    assert render('inactivo', 0, flash='gesto', flash_age=.2) == [(255, 255, 255)] * N
    assert render('inactivo', 0, flash='gesto', flash_age=.6) != [(255, 255, 255)] * N
    lost = [render('inactivo', 0, flash='perdida', flash_age=a)[0] for a in (.1, .35, .5, .8)]
    assert lost[0] == lost[2] != lost[1]                      # dos destellos


class Clock:
    def __init__(self):
        self.now = 10.0

    def __call__(self):
        return self.now


@pytest.fixture
def robot(tmp_path):
    clock = Clock()
    return MotionController(ConfigStore(tmp_path / 'm.json'), clock=clock), clock


def test_priority_matches_safety(robot):
    r, clock = robot
    assert choose(r)[0] == 'desarmado'
    r.state = State.INACTIVO
    assert choose(r)[0] == 'inactivo'
    r.state, r.manual = State.MANUAL, {'angle': 90}
    assert choose(r)[:2] == ('manual', 1)
    r.manual = {'angle': -90}
    assert choose(r)[:2] == ('manual', -1)
    r.state, r.current = State.ACCION, {'name': 'Saludar'}
    assert choose(r)[0] == 'saludo'
    r.state = State.SIGUIENDO
    assert choose(r)[0] == 'siguiendo'
    r.battery.latched = 'load'
    assert choose(r)[0] == 'bateria_critica'
    r.emergency = True
    assert choose(r)[0] == 'emergencia'


def test_link_sends_at_10hz_and_flags_gesture(robot):
    r, clock = robot
    sent = []
    link = LedLink(sender=sent.append)
    for k in range(30):
        link.update(r, 10 + k * .02)
    assert 5 <= len(sent) <= 7
    r.gestures.last = {'time': 10.7, 'label': '✋'}
    link.update(r, 11.0)
    message = json.loads(sent[-1])
    assert message['flash'] == 'gesto' and message['pattern'] == 'desarmado'


def test_controller_tick_feeds_the_link(robot):
    r, clock = robot
    sent = []
    r.led_link = LedLink(sender=sent.append)
    clock.now += .2
    r.tick(clock.now)
    r.emergency_stop('prueba')
    clock.now += .2
    r.tick(clock.now)
    assert json.loads(sent[-1])['pattern'] == 'emergencia'


def load_service():
    spec = importlib.util.spec_from_file_location('led_service', 'scripts/led_service.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_service_rejects_unknown_and_shows_server_down():
    module = load_service()
    clock = Clock()
    frames = []
    service = module.LedService(lambda p, b: frames.append((p, b)), clock, brightness=.08)
    service.frame()
    assert frames[-1][0] in ([AMBER] * N, [(0, 0, 0)] * N) and frames[-1][1] == .08
    for bad in (b'rm -rf /', b'{"pattern": "os.system"}', b'{"pattern": "inactivo", "flash": "fuego"}', b'\xff'):
        assert not service.handle(bad)
    assert service.rejected == 4
    assert service.handle(json.dumps({'pattern': 'bloqueado'}).encode())
    service.frame()
    assert frames[-1][0] == [(255, 0, 0)] * N
    clock.now += 2.5                                           # sin mensajes: servidor caído
    service.frame()
    assert frames[-1][0] in ([AMBER] * N, [(0, 0, 0)] * N) and frames[-1][0] != [(255, 0, 0)] * N


def test_service_flash_plays_once_per_id():
    module = load_service()
    clock = Clock()
    frames = []
    service = module.LedService(lambda p, b: frames.append(p), clock)
    msg = {'pattern': 'inactivo', 'flash': 'gesto', 'flash_id': 1}
    service.handle(json.dumps(msg).encode())
    assert service.frame() == [(255, 255, 255)] * N
    clock.now += 1
    service.handle(json.dumps(msg).encode())                  # mismo id: no repite
    assert service.frame() != [(255, 255, 255)] * N


def test_driver_shows_each_pixel_with_capped_brightness():
    class Strip:
        def __init__(self): self.pixels, self.shown = {}, 0
        def setPixelColorRGB(self, i, r, g, b): self.pixels[i] = (r, g, b)
        def show(self): self.shown += 1
    strip = Strip()
    leds = LEDs(1, strip=strip)
    leds.show([(255, 0, 0)] + [(0, 0, 255)] * 6, .1)
    assert strip.pixels[0] == (26, 0, 0) and strip.pixels[6] == (0, 0, 26) and strip.shown == 1
    with pytest.raises(ValueError):
        leds.show([(0, 0, 0)] * 7, .5)
    with pytest.raises(ValueError):
        leds.show([(0, 0, 0)] * 6, .1)
