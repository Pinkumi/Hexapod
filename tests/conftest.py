"""Barrera común: ninguna prueba automatizada puede abrir el bus físico."""
import pytest


@pytest.fixture(autouse=True)
def isolate_physical_servo_runtime(tmp_path,monkeypatch):
    from app.commissioning import api
    from app.commissioning import manager as module
    def forbidden(*args,**kwargs):
        raise AssertionError('Las pruebas automatizadas no pueden abrir I²C real')
    monkeypatch.setattr(module,'HardwareSession',forbidden)
    service=module.ServoTestManager(tmp_path/'physical-tests',session_factory=forbidden)
    monkeypatch.setattr(api,'manager',service)
    yield
    service.close()
