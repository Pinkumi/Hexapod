"""Movimiento coordinado: cinemática, marcha, seguridad y máquina de estados.

Ningún módulo de este paquete abre hardware al importarse. La salida física solo
existe a través de `output.PhysicalOutput`, que usa el escritor PCA9685 del
paquete `commissioning` y su sesión I²C exclusiva.
"""
