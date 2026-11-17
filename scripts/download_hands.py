"""Descarga verificable y única del paquete oficial MediaPipe; ejecución manual."""
from pathlib import Path
import hashlib,json
from urllib.request import urlopen
root=Path(__file__).resolve().parents[1]
manifest=json.loads((root/'models/hand-manifest.json').read_text())
path=root/'models/hand_landmarker.task'
if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest()==manifest['sha256']:
    print('Modelo de manos verificado; sin descarga')
else:
    data=urlopen(manifest['url'],timeout=60).read(10_000_000)
    if hashlib.sha256(data).hexdigest()!=manifest['sha256']: raise ValueError('Hash incorrecto; archivo previo conservado')
    temp=path.with_suffix('.part');temp.write_bytes(data);temp.replace(path)
    print('Modelo de manos descargado y verificado')
