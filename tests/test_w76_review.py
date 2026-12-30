"""Interleaved cloud, MQTT and offline checks against ROKI 0.5.0."""
from types import SimpleNamespace as NS
import sys
import pytest
from test_w76_panel import GUID,OTHER_GUID,m,body,_topic
from test_w76_slim import control,st,T,Tracker

# 310 local heartbeat samples share these tags/widths. No private bytes.
HEART=bytes([21])+bytes(13)+bytes([2,23,1,0,25,1,0])

@pytest.fixture
def rig(monkeypatch):
    ctl=control()
    c=ctl.c
    c._last_seen={}
    c.w76g2_panel=ctl
    clock=NS(seconds=0)
    timer=NS(time=lambda:T+clock.seconds,monotonic=lambda:clock.seconds)
    monkeypatch.setattr(st,'time',timer)
    monkeypatch.setattr(sys.modules[type(c).__module__],'time',timer)
    def send(cmd,payload,source=GUID,topic=None):
        c._handle_mqtt_message(topic or _topic(),source.encode()+bytes([cmd])+payload)
    def cloud(**over):
        c.data={GUID:dict(dict(powerState=2,workMode=4,workProgressState=0,
            workRemainSeconds=35,fanSwitch=0,doorLockState=0,automaticDoorState=0,
            reservationSwitch=0,reservationRemainingTime=0,alarm=0),**over)}
        ctl.stats.update()
    return NS(c=c,t=ctl.stats.tracker,stats=ctl.stats,clock=clock,send=send,cloud=cloud)

def report(step=0,left=35,fan=0,mode=4):
    b=bytearray(body(2,mode,fan=fan))
    b[3:5]=left.to_bytes(2,'little')
    if step is not None:
        b[20]+=1
        b.extend([10,1,step])
    return bytes(b)

def test_start_not_lost_to_stale_ready(rig):
    r=rig
    r.send(135,report())
    r.clock.seconds=5
    r.cloud(powerState=1,workMode=5,workRemainSeconds=7800)
    assert r.t.active and r.t.active["start"]==T
    assert r.t.label=="洗涤中"
    r.clock.seconds=18
    r.send(141,HEART)
    r.send(135,b'invalid')
    r.clock.seconds=35
    r.stats.update()  # cross-device notification reusing skipped snapshot
    assert r.t.last==T
    r.cloud(workRemainSeconds=34)
    assert r.t.last==T+35 and r.t.active['ticks']==1

def test_no_reverse_steps_on_stale_cloud(rig):
    r=rig
    r.send(135,report(1,12,mode=5))
    r.clock.seconds=2
    r.send(135,report(2,11,1,5))
    r.clock.seconds=18
    r.cloud(workMode=5,workProgressState=1,workRemainSeconds=12)
    r.clock.seconds=20
    r.send(135,report(2,11,1,5))
    assert [(x['progress'],x['fan']) for x in r.t.active['steps']]==[(1,0),(2,1)]
    r.clock.seconds=55
    r.cloud(workMode=5,workProgressState=2,workRemainSeconds=10,fanSwitch=1)
    assert r.t.active['left']==10

def test_phase_entity_does_not_show_skipped_cloud_state(rig,monkeypatch):
    helpers=sys.modules["homeassistant.helpers.update_coordinator"]
    if not hasattr(helpers,"CoordinatorEntity"):
        class Base:
            def __class_getitem__(cls,key):return cls
        monkeypatch.setattr(helpers,"CoordinatorEntity",Base,raising=False)
    from custom_components.robam_roki.sensor import W76Measurement
    rig.send(135,report(1,20))
    rig.clock.seconds=8
    rig.cloud(powerState=1,workMode=5)
    entity=NS(coordinator=rig.c,key="wash_phase",properties=rig.c.data[GUID])
    assert W76Measurement.native_value.fget(entity)=='漂洗中'
    rig.clock.seconds=35
    rig.c.async_apply(OTHER_GUID,{"light":1})
    rig.stats.update()
    entity.properties=rig.c.data[GUID]
    assert W76Measurement.native_value.fget(entity)=='漂洗中'
    rig.cloud(powerState=1,workMode=5)
    entity.properties=rig.c.data[GUID]
    assert W76Measurement.native_value.fget(entity)=='待选择'

def test_reheat_does_not_overrule_shared_code(rig):
    def sample(at,raw):
        rig.clock.seconds=at
        b=bytearray(report(1,40,mode=5))
        b[20]+=1
        b.extend([1,2,raw & 255,raw>>8])
        rig.send(135,b)
    sample(0,480)
    sample(2,265)
    rig.clock.seconds=6
    rig.cloud(workMode=5,workProgressState=0,workRemainSeconds=41)
    sample(10,365)
    assert rig.t.label=='洗涤或漂洗'

def test_alarm_during_priority_is_recorded(rig):
    rig.send(135,report())
    rig.clock.seconds=4
    rig.cloud(alarm=7)
    assert rig.t.active['fault'] and rig.t.label=='报警'

def test_missing_progress_allows_cloud(rig):
    rig.send(135,report(None,20))
    rig.clock.seconds=2
    rig.cloud(workProgressState=1,workRemainSeconds=20)
    assert rig.t.label=='漂洗中'

def test_completion_during_priority(rig):
    for i in range(3):
        rig.clock.seconds=60*i
        rig.send(135,report(1,3-i))
    rig.clock.seconds=122
    rig.send(141,bytes([12,108,0,52]))
    rig.clock.seconds=126
    rig.cloud(powerState=0,workMode=0,workRemainSeconds=0)
    assert rig.t.usage(T+126)['total']==dict(ml=10800,wh=520,ml_count=1,wh_count=1)

@pytest.mark.parametrize("power,mode,left",[(0,0,0),(4,4,0),(2,27,60),(2,28,60)])
def test_terminal_before_event_and_next_start(rig,power,mode,left):
    for i in range(3):
        rig.clock.seconds=60*i
        rig.send(135,report(1,3-i))
    rig.clock.seconds=125
    rig.cloud(powerState=power,workMode=mode,workRemainSeconds=left)
    rig.clock.seconds=126
    rig.send(141,bytes([12,108,0,52]))
    rig.clock.seconds=140
    rig.send(135,report())
    assert rig.t.active['left']==35
    assert rig.t.usage(T+140)['total']==dict(ml=10800,wh=520,ml_count=1,wh_count=1)

def test_initial_stale_standby_is_not_an_end(rig):
    rig.send(135,report())
    rig.clock.seconds=8
    rig.cloud(powerState=0,workMode=0,workRemainSeconds=0)
    assert rig.t.active['left']==35 and not rig.t.rows

def test_real_coordinator_keeps_cache_reference(rig):
    rig.cloud()
    props=rig.c.data[GUID]
    rig.clock.seconds=60
    rig.c.async_apply(OTHER_GUID,{"light":1})
    assert rig.c.data[GUID] is props
    rig.stats.update()
    assert rig.t.last==T
    rig.c.async_set_updated_data({GUID:{}})
    assert rig.c.data[GUID] is props
    rig.stats.update()
    assert rig.t.last==T
    rig.cloud()
    assert rig.t.last==T+60

@pytest.mark.parametrize("cmd,payload",[(128,b'0'),(130,b''),(132,b'1'),(134,b'0123456789'),(136,b'0'),
                                        (135,b'bad'),(141,b''),(141,bytes([21])),(141,bytes([21])+bytes(20))])
def test_no_online_from_echo_or_corruption(rig,cmd,payload):
    rig.send(cmd,payload)
    rig.send(141,HEART,topic="wrong-topic")
    assert rig.c.online_state(GUID) is None

def test_heartbeat_diagnostics_stable_and_expire(rig):
    c=rig.c
    c._last_seen[GUID]=T-100
    assert c.online_state(GUID) is False
    details=[]
    for i in range(0,602,2):
        rig.clock.seconds=i
        rig.send(141,HEART)
        assert c.online_state(GUID) is True
        details.append(c.online_details(GUID))
    assert all(d==details[0] for d in details)
    assert not rig.t.events and not rig.t.last
    rig.clock.seconds=661
    assert c.online_state(GUID) is False
    assert c.online_details(GUID)['最近上报']
    c._mqtt_connected=False
    assert c.online_state(GUID) is None

def test_passive_status_and_other_device(rig):
    rig.send(135,report())
    assert rig.c.online_state(GUID) is True
    rig.c._last_seen[OTHER_GUID]=T
    assert rig.c.online_details(OTHER_GUID)['最近上报']
    assert rig.c.online_state(OTHER_GUID) is True

def test_middle_byte_kept_without_assuming_water_high_byte():
    t=Tracker()
    t.event(bytes([12,100,1,52]),T)
    assert t.latest['ml']['value']==10000
    assert Tracker(t.dump()).events[-1]['values']==[100,1,52]
