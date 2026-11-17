#!/usr/bin/env python3
"""Prueba explícita de servidor/cámara real. Guarda métricas, nunca fotogramas.

El servidor debe estar iniciado; inicia CSI, compara perfiles y deja BALANCED activo.
"""
import argparse
import json
import statistics
import threading
import time
from pathlib import Path
from urllib.request import Request, urlopen

parser=argparse.ArgumentParser()
parser.add_argument('--url',default='http://127.0.0.1:8000')
parser.add_argument('--seconds',type=int,default=60)
args=parser.parse_args()
def api(path,body=None):
    request=Request(args.url+path, data=None if body is None else json.dumps(body).encode(), headers={'Content-Type':'application/json'})
    with urlopen(request,timeout=20) as response: return json.load(response)

assert '/api/vision/start' in api('/openapi.json')['paths']
state=api('/api/camera/start',{})
assert state['available'],state
stream_result={'jpeg_count':0,'error':None}
finished=threading.Event()
def stream():
    try:
        with urlopen(args.url+'/stream.mjpg',timeout=10) as response:
            previous=b''
            while not finished.is_set():
                block=response.read(32768)
                if not block: raise RuntimeError('MJPEG terminado antes de la prueba')
                stream_result['jpeg_count']+=(previous+block).count(b'\xff\xd8')
                previous=block[-1:]
    except Exception as e: stream_result['error']=str(e)
thread=threading.Thread(target=stream,daemon=True);thread.start()
report={}
try:
    for profile in ('ECO','BALANCED','PERFORMANCE'):
        api('/api/vision/stop',{})
        api('/api/vision/settings',{'profile':profile,'classes':['person','chair','dining table','bottle','backpack','tv','cell phone'],'confidence':.3})
        api('/api/vision/start',{})
        samples=[]; end=time.monotonic()+args.seconds
        while time.monotonic()<end:
            s=api('/api/robot/state');v=s['vision']
            if v['error']: raise RuntimeError(v['error'])
            if not v['loading']:
                samples.append({'video_fps':s['camera']['fps'],'ai_fps':v['fps'],'latency_ms':v['latency_ms'],
                    **v['metrics'],'people_count':v['people_count'],'skipped':v['skipped_frames']})
            time.sleep(1)
        numeric={}
        for key in ('video_fps','ai_fps','latency_ms','cpu_percent','memory_mb','temperature_c'):
            values=[s[key] for s in samples if s.get(key) is not None]
            numeric[key]={'mean':round(statistics.mean(values),2),'max':round(max(values),2)} if values else None
        report[profile]={'seconds':args.seconds,'metrics':numeric,'person_seen':any(s['people_count'] for s in samples),'samples':len(samples)}
        print(profile,json.dumps(report[profile]),flush=True)
    api('/api/vision/stop',{})
    assert api('/api/camera/status')['available'],'Apagar IA apagó la cámara'
    api('/api/vision/settings',{'profile':'BALANCED','confidence':.3})
    api('/api/vision/start',{})
finally:
    finished.set();thread.join(12)
    report['stream']=stream_result
    Path('artifacts').mkdir(exist_ok=True)
    Path('artifacts/vision-benchmark.json').write_text(json.dumps(report,indent=2))
    print('STREAM',stream_result,flush=True)
