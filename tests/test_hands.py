from app.vision.hands import WaveDetector

def test_wave_requires_repetition_and_has_cooldown():
    d=WaveDetector()
    xs=[.3,.4,.5,.4,.3,.4,.5]
    events=[d.update(i*.2,x,.4,True) for i,x in enumerate(xs)]
    assert sum(events)==1
    assert not any(d.update(1.4+i*.2,x,.4,True) for i,x in enumerate(xs))

def test_static_or_back_hand_never_waves():
    for valid in (True,False):
        d=WaveDetector()
        assert not any(d.update(i*.2,.5 if valid else .3+(i%3)*.15,.4,valid) for i in range(40))

def test_loss_and_change_of_hand_reset_history():
    d=WaveDetector()
    for i,x in enumerate([.3,.4,.5,.4]): d.update(i*.2,x,.4,True,'Right')
    assert not d.update(1.5,.3,.4,True,'Left')
    assert not d.update(1.7,.5,.4,True,'Left')
