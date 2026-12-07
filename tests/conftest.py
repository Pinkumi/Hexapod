"""Barrera común: ninguna prueba automatizada puede abrir el bus físico."""
import os
import tempfile

import pytest

# Antes de importar la app: la configuración de movimiento de las pruebas nunca toca config/.
os.environ['HEXAVISION_MOTION_CONFIG_DIR'] = tempfile.mkdtemp(prefix='hexavision-motion-test-')


@pytest.fixture(autouse=True)
def isolate_physical_servo_runtime(tmp_path,monkeypatch):
    from app.commissioning import api
    from app.commissioning import manager as module
    def forbidden(*args,**kwargs):
        raise AssertionError('Las pruebas automatizadas no pueden abrir I²C real')
    monkeypatch.setattr(module,'HardwareSession',forbidden)
    from app.commissioning import pca
    monkeypatch.setattr(pca,'HardwareSession',forbidden)
    service=module.ServoTestManager(tmp_path/'physical-tests',session_factory=forbidden)
    monkeypatch.setattr(api,'manager',service)
    yield
    service.close()
