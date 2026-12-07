"""Manos MediaPipe sobre frames CSI compartidos; gestos temporales, sin actuadores."""
from collections import deque
from copy import deepcopy
from pathlib import Path
import math
import threading
import time
from ..motion.gestures import classify


class WaveDetector:
    def __init__(self):
        self.samples = deque()
        self.last_event = -100.
        self.identity = None

    def update(self, now, x, y, valid, identity='hand', amplitude=.06):
        discontinuity = self.samples and (now-self.samples[-1][0] > .6 or
            math.hypot(x-self.samples[-1][1],y-self.samples[-1][2]) > .35)
        if not valid or discontinuity or identity != self.identity:
            self.samples.clear()
        self.identity = identity
        if not valid: return False
        self.samples.append((now,x,y))
        while self.samples and now-self.samples[0][0] > 3: self.samples.popleft()
        if len(self.samples)<5 or now-self.samples[0][0]<.7 or now-self.last_event<5: return False
        if max(p[2] for p in self.samples)-min(p[2] for p in self.samples) > .25: return False
        anchor=self.samples[0][1];direction=turns=0
        for _,position,_ in self.samples:
            delta=position-anchor
            if direction==0:
                if abs(delta)>=amplitude: direction=1 if delta>0 else -1;anchor=position
            elif (position-anchor)*direction>0:
                anchor=position
            elif abs(delta)>=amplitude:
                direction=-direction;anchor=position;turns+=1
        if turns>=2:
            self.last_event=now;self.samples.clear();return True
        return False


def palm_properties(points, world, side):
    """Estimación geométrica, no clasificación infalible de palma/dorso."""
    import numpy as np
    p=np.array([[v.x,v.y,v.z] for v in world])
    normal=np.cross(p[5]-p[0],p[17]-p[0])
    norm=np.linalg.norm(normal)
    facing=float(normal[2]/norm) if norm>1e-8 else 0.
    # Cámara sin espejo: derecha de la persona tiene normal de palma hacia -Z.
    frontal=(facing < -.65 if side=='Right' else facing > .65)
    extended=0
    for mcp,pip,tip in ((5,6,8),(9,10,12),(13,14,16),(17,18,20)):
        a=p[pip]-p[mcp];b=p[tip]-p[pip]
        cosine=float(np.dot(a,b)/(np.linalg.norm(a)*np.linalg.norm(b)+1e-9))
        extended+=int(cosine>.65 and np.linalg.norm(p[tip]-p[0])>np.linalg.norm(p[pip]-p[0])*1.12)
    return frontal,extended>=4,facing


class HandService:
    def __init__(self,camera):
        self.camera=camera
        self._lock=threading.RLock();self._lifecycle=threading.Lock()
        self._stop=threading.Event();self._thread=None
        self.enabled=False;self.error=None;self.loading=False
        self.hands=[];self._stamp=0.;self.latency_ms=None;self.fps=0.
        self.frame_size=None;self.event=None;self._event_time=0.;self._event_id=0
        self.model=Path(__file__).resolve().parents[3]/'models/hand_landmarker.task'

    def start(self):
        with self._lifecycle:
            if self._thread and self._thread.is_alive(): return self.status()
            if not self.camera.status()['available']:
                self.error='Enciende primero la cámara';return self.status()
            if not self.model.is_file():
                self.error='Falta models/hand_landmarker.task';return self.status()
            with self._lock:
                self.error=None;self.enabled=self.loading=True;self.hands=[];self.event=None
                self._stop.clear();self._thread=threading.Thread(target=self._run,daemon=True,name='hexavision-hands');self._thread.start()
            return self.status()

    def _run(self):
        detector=None
        try:
            from .hand_model import HandModel
            from .worker import system_metrics
            detector=HandModel(self.model)
            wave=WaveDetector();last=0;marks=deque(maxlen=20)
            with self._lock: self.loading=False
            while not self._stop.is_set():
                begin=time.monotonic()
                if not self.camera.status()['available']: raise RuntimeError('Cámara apagada o fallida')
                sample=self.camera.latest_frame(last,.4)
                if sample is None: self._stop.wait(.05);continue
                last,frame=sample;stamp=self.camera.frame_timestamp(last)
                if stamp is None: continue
                temp=system_metrics()['temperature_c']
                if temp is not None and temp>=78: raise RuntimeError('Manos detenidas por temperatura')
                result=detector.detect(frame)
                hands=[];now=time.monotonic()
                for landmarks,world,category in result:
                    side=category.category_name
                    front,opened,normal=palm_properties(landmarks,world,side)
                    center=landmarks[9];width=math.hypot(landmarks[5].x-landmarks[17].x,landmarks[5].y-landmarks[17].y)
                    detected=wave.update(stamp,center.x,center.y,front and opened and category.score>=.7,side,max(.045,width*.55))
                    points=[{'x':p.x,'y':p.y,'z':p.z} for p in landmarks]
                    gesture=classify(points,[{'x':p.x,'y':p.y,'z':p.z} for p in world],category.score,
                                     frame_size=(frame.shape[1],frame.shape[0]))
                    hands.append({'points':points,'side':side,'confidence':category.score,'palm_front':front,
                        'open':opened,'normal_z':normal,'gesture':gesture,'gestures':[gesture] if gesture else []})
                    if detected:
                        self._event_id+=1;self.event={'id':self._event_id,'type':'WAVE_DETECTED','message':'SALUDO DETECTADO'};self._event_time=now
                if not hands: wave.update(stamp,0,0,False)
                with self._lock:
                    if self._stop.is_set(): break
                    self.hands=hands;self._stamp=stamp;self.frame_size=[frame.shape[1],frame.shape[0]]
                    self.latency_ms=round((now-begin)*1000,1);marks.append(now)
                    self.fps=round((len(marks)-1)/(marks[-1]-marks[0]),1) if len(marks)>1 else 0.
                self._stop.wait(max(0,.2-(time.monotonic()-begin)))
        except Exception as exc:
            with self._lock: self.error=f'{type(exc).__name__}: {exc}'
        finally:
            if detector is not None: detector.close()
            with self._lock: self.enabled=self.loading=False;self.hands=[]

    def stop(self):
        with self._lifecycle:
            self._stop.set()
            if self._thread: self._thread.join(5)
            with self._lock: self.enabled=False;self.hands=[];self.event=None
        return self.status()

    def status(self):
        with self._lock:
            age=time.monotonic()-self._stamp if self._stamp else None
            fresh=self.enabled and age is not None and age<.8 and self.camera.status()['available']
            return {'enabled':self.enabled,'loading':self.loading,'error':self.error,
                'hands':deepcopy(self.hands) if fresh else [],'frame_size':self.frame_size,
                'frame_timestamp':self._stamp,'age_seconds':age,'fps':self.fps if fresh else 0,'latency_ms':self.latency_ms,
                'event':self.event if self.enabled and time.monotonic()-self._event_time<3 else None}
