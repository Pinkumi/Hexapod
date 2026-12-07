"""Modelos oficiales MediaPipe Palm + Hand Landmarks mediante LiteRT CPU.

Reproduce contratos SSD anchors 8/16 y ROI orientada; evita la wheel Tasks con AES.
"""
from pathlib import Path
from types import SimpleNamespace as Point
import zipfile
import cv2
import numpy as np

class HandModel:
    def __init__(self, task_path, num_threads=1):
        # 1 hilo: medido en la Pi 4 con YOLOX a 2 hilos → personas 5,2 FPS y manos 5,0 FPS
        # (con 2 hilos las personas bajaban a 4,9 FPS por contención).
        from ai_edge_litert.interpreter import Interpreter
        with zipfile.ZipFile(task_path) as task:
            self.palm=Interpreter(model_content=task.read('hand_detector.tflite'),num_threads=num_threads)
            self.landmark=Interpreter(model_content=task.read('hand_landmarks_detector.tflite'),num_threads=num_threads)
        for model in (self.palm,self.landmark): model.allocate_tensors()
        self.anchors=np.array([((x+.5)/grid,(y+.5)/grid) for grid,count in ((24,2),(12,6))
                              for y in range(grid) for x in range(grid) for _ in range(count)],np.float32)

    def _run(self, model, image):
        model.set_tensor(model.get_input_details()[0]['index'],image[None].astype(np.float32)/255.)
        model.invoke()
        return [model.get_tensor(d['index'])[0] for d in model.get_output_details()]

    def detect(self, frame):
        height,width=frame.shape[:2];ratio=min(192/width,192/height)
        nw,nh=round(width*ratio),round(height*ratio);px,py=(192-nw)//2,(192-nh)//2
        padded=np.zeros((192,192,3),np.uint8)
        padded[py:py+nh,px:px+nw]=cv2.resize(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB),(nw,nh))
        boxes,logits=self._run(self.palm,padded)
        scores=1/(1+np.exp(-np.clip(logits[:,0],-80,80)))
        # Una mano por frame limita CPU y evita combinar dos manos al reconocer saludo.
        for idx in np.argsort(scores)[-5:][::-1]:
            if scores[idx]<.65: break
            row=boxes[idx];center=(row[:2]+self.anchors[idx]*192-[px,py])/ratio
            size=row[2:4]/ratio
            keys=(row[4:].reshape(7,2)+self.anchors[idx]*192-[px,py])/ratio
            up=keys[2]-keys[0];length=np.linalg.norm(up)
            if length<1: continue
            up/=length;right=np.array([-up[1],up[0]])
            center+=up*size[1]*.5
            side=max(size)*2.6
            if side<10: continue
            # Imagen->ROI; ejes: derecha / abajo, muñeca en zona inferior.
            top_left=center-right*side/2+up*side/2
            src=np.float32([top_left,top_left+right*side,top_left-up*side])
            matrix=cv2.getAffineTransform(src,np.float32([[0,0],[224,0],[0,224]]))
            crop=cv2.warpAffine(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB),matrix,(224,224))
            landmarks,presence,handedness,world=self._run(self.landmark,crop)
            if float(presence[0])<.65: continue
            points=landmarks.reshape(21,3);inverse=cv2.invertAffineTransform(matrix)
            xy=cv2.transform(points[:,:2][None],inverse)[0]
            normalized=[Point(x=float(v[0]/width),y=float(v[1]/height),z=float(p[2]*side/224/width)) for v,p in zip(xy,points)]
            world=world.reshape(21,3)
            world_points=[Point(x=float(right[0]*p[0]-up[0]*p[1]),y=float(right[1]*p[0]-up[1]*p[1]),z=float(p[2])) for p in world]
            score=float(handedness[0]);name='Right' if score>.5 else 'Left'
            return [(normalized,world_points,Point(category_name=name,score=max(score,1-score))) ]
        return []

    def close(self):
        self.palm=None;self.landmark=None
