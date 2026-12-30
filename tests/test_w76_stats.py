"""Offline observation tests. No connected device required."""
import json
from types import SimpleNamespace as NS
import pytest
from test_w76_panel import m,GUID,_topic,_make_coordinator
from custom_components.robam_roki.w76g2_stats import Passive
from custom_components.robam_roki.dishwasher.statistics import celsius,cloud,month
from test_w76_slim import Tracker,stage,measured


EVENT=bytes((12,100,1,90))
T=1798370400
def s(**over):
    return dict(dict(mode=1,power=2,alarm=0,left=3,progress=2,temperature_raw=466,fan=1,auto=0,door=0,delay=0,reserved=0),**over)
def finish(t,start=T,before=False,**over):
    for i in range(3):t.observe(s(left=3-i),start+i*60)
    if before:t.event(EVENT,start+155)
    ending=dict(mode=0,power=0,left=0,fan=0)
    t.observe(s(**{**ending,**over}),start+180)
def clone(t):
    return Tracker(json.loads(json.dumps(t.dump())))

@pytest.mark.parametrize("raw,expected",[(466,46.6),("557",55.7),(1,0.1),(999,99.9),(0,None),(True,None),(None,None),(-2,None),(1000,None),("unknown",None),("46.6",None),(46.6,None)])
def test_temperature(raw,expected):
    assert celsius(raw)==expected
    assert celsius(cloud({"currentWaterTemp":raw})["temperature_raw"])==expected

@pytest.mark.parametrize("over,expected",[
    ({"mode":4},"运行中"),({"mode":4,"progress":0},"洗涤中"),
    ({"mode":5,"progress":0},"洗涤中"),({"mode":15,"progress":0},"洗涤中"),
    ({"mode":25},"开门换气"),({"mode":27},"UV 储存"),({"mode":28},"储存交替阶段（28）"),
    ({"mode":29},"独立干燥"),({"power":0},"待机 · 风机上报开启"),({"power":3},"已暂停"),
    ({"alarm":1},"报警"),({"reserved":1},"预约中"),({"delay":10},"预约中"),
    ({"progress":1},"漂洗中"),({"power":4},"已完成"),
    ({"left":0},"运行中"),({"reserved":None},"运行中"),({"fan":0},"烘干中")])
def test_stage(over,expected):
    assert stage(s(**over))==expected

def test_temperatures_do_not_reclassify_progress():
    t=Tracker()
    for i,n in enumerate([230,445,250,310,360,210,320,400]):
        t.observe(s(progress=0,temperature_raw=n,left=118),T+30*i)
        assert t.label=="洗涤中"
    t.observe(s(progress=1),T+250)
    assert t.label=="漂洗中"
    t.observe(s(mode=5,progress=1),T+260)
    assert t.label=="洗涤或漂洗"
    t.observe(s(mode=5,progress=1,temperature_raw=260),T+270)
    t.observe(s(mode=5,progress=1,temperature_raw=330),T+300)
    assert t.label=="洗涤或漂洗"

@pytest.mark.parametrize("end",[{},dict(power=4,mode=1),dict(mode=28,power=2,left=60),dict(mode=27,power=2,left=59)])
@pytest.mark.parametrize("before",[False,True])
def test_completion(end,before):
    t=Tracker()
    finish(t,before=before,**end)
    t=clone(t)
    for i in (181,182,201):
        t.event(EVENT,T+i)
    t.observe(s(mode=0,power=0,left=0,fan=1),T+202)
    t=clone(t)
    assert len(t.rows)==1
    result=t.usage(T+300)
    assert result['monthly']==result['total']==dict(ml=10000,wh=900,ml_count=1,wh_count=1)
    assert t.usage(T+32*86400)['monthly']=={}
    assert t.rows[0]['terminal']['mode']==end.get('mode',0)
    assert t.label=="未知"

def test_extended_event_sanitized():
    private=b'1234567890'
    event=bytes([12,108,0,52])+private+bytes([1,20,4,76,0,0,0])
    t=Tracker()
    finish(t)
    t.event(event,T+182)
    t.event(bytes([16,0]),T+183)
    t.observe(s(power=0,left=0,mode=0),T+190)
    assert len(t.events)==1 and private.decode() not in json.dumps(t.dump())
    assert t.usage(T)['total']==dict(ml=10800,ml_count=1,wh=520,wh_count=1)
    assert not t.usage(T).get("events")

@pytest.mark.parametrize("body",[b'',b'\x0c',b'\x0c\x01',b'\x0c\x00\x00\x00',bytes((12,255,255,255)),bytes((21,1,2,3)),bytes([12,0,0,0])+b'1234567890'])
def test_garbage(body):
    t=Tracker()
    finish(t)
    t.event(body,T+190)
    assert t.usage(T)['total']=={}
    assert '1234567890' not in json.dumps(t.dump())

@pytest.mark.parametrize("case",['stop','fault','interrupted','offline','early_event','late_event','scheduled','other_mode','missing','never_started'])
def test_no_billing(case):
    t=Tracker()
    for i in range(3):
        if case=='never_started':break
        t.observe(s(left=3-i,alarm=int(case=='fault' and i==1),reserved=int(case=='scheduled'),mode=27 if case=='other_mode' else 1),T+60*i)
        if case=='early_event' and not i:t.event(EVENT,T)
    if case=='stop':t.mark_stop()
    if case=='interrupted':t.observe(s(power=1),T+140)
    t.observe(s(mode=0,power=0,left=0),T+(370 if case=='offline' else 180))
    if case not in ('early_event','missing'):t.event(EVENT,T+(400 if case in ('offline','late_event') else 185))
    assert t.usage(T)['total']=={}

def test_bounded_and_months():
    t=Tracker()
    for i in range(200):
        finish(t,T+i*86400,before=True)
    t=clone(t)
    assert len(t.rows)==180 and len(t.events)==24
    u=t.usage(T+199*86400+200)
    assert len(u['recent'])==20
    assert u['total']['ml_count']==200 and u['total']['wh']==180000
    assert u['monthly']['wh_count']==sum(month(r['end'])==u['month'] for r in t.rows)

def test_passive_path_no_writes(monkeypatch):
    c=_make_coordinator()
    ctl=m.Control(NS(states=NS(async_set=lambda *args:None)),c,GUID,None)
    c.w76g2_panel=ctl
    c._mqtt=NS(connected=True)
    c.data={GUID:dict(powerState=2,workMode=1,workProgressState=2,workRemainSeconds=8,
                      alarm=0,reservationSwitch=0,reservationRemainingTime=0,currentWaterTemp='466')}
    saved=[]
    ctl.stats=Passive(ctl,NS(async_delay_save=lambda f,d:saved.append(f())),None)
    ctl.stats.update()
    assert ctl.stats.live()['phase']=='烘干中'
    packet=GUID.encode()+bytes([141])+EVENT
    ctl.receive('other',packet)
    ctl.receive(_topic(),b'x'*17+packet[17:])
    assert not ctl.stats.tracker.events
    c._handle_mqtt_message(_topic(),packet)
    assert saved[-1]['events'][-1]['values']==[100,1,90]
    assert ctl.history()['records']==[]
    assert ctl.history()['usage']['last']['ml']['value']==10000
    ctl.receive(_topic(),GUID.encode()+bytes([135,0]))
    assert not ctl.stats.failed
    ctl.closed=True
    ctl.stats.ingest("event",bytes([11,0]))
    assert len(ctl.stats.tracker.events)==1

def test_reference_direct_without_ha_cycle():
    t=Tracker()
    t.event(bytes([12,108,0,52]),T)
    t.observe(s(power=0,mode=0,left=0),T+15)
    t=clone(t)
    t.event(bytes([12,0,0,0]),T+20)
    assert t.latest==dict(ml=dict(value=10800,at=T),wh=dict(value=520,at=T))
    t.event(bytes([12,31,0,0]),T+50)
    assert t.latest['ml']==dict(value=3100,at=T+50)
    assert t.latest['wh']==dict(value=520,at=T)
    assert t.usage(T+60)['total']=={} and not t.rows

@pytest.mark.parametrize('b',[b'',b'\x0c',b'\x0c\x01\x02',bytes([21,108,0,52]),bytes([12,0,0,0])])
def test_reference_ignored(b):
    t=Tracker()
    t.event(b,T)
    assert t.latest=={}

def test_reference_separate_and_dedup():
    t=Tracker()
    finish(t)
    ev=bytes([12,108,0,52])+b'0000000000'+bytes([1,25,1,13])
    t.event(ev,T+185)
    t=clone(t)
    t.event(ev,T+206)
    t.event(bytes([12,0,0,0])+ev[4:],T+230)
    u=t.usage(T+240)
    assert u['total']==u['monthly']==dict(ml=10800,wh=520,ml_count=1,wh_count=1)
    assert u['total']['wh_count']==1
    assert u['recent'][0]['ml']==10800
    assert u['recent'][0]['wh']==520
    assert clone(t).usage(T+32*86400)['monthly']=={}
    t.event(bytes([12,60,0,70]),T+250)
    assert not t.usage(T+251)['total']

def test_reference_broker_to_listener():
    c=_make_coordinator()
    ctl=m.Control(NS(states=NS(async_set=lambda *args:None)),c,GUID,None)
    c.w76g2_panel=ctl
    saved=[];updates=[]
    ctl.stats=Passive(ctl,NS(async_delay_save=lambda f,d:saved.append(f())),None)
    ctl.stats.listeners.add(lambda:updates.append(True))
    c._handle_mqtt_message(_topic(),GUID.encode()+bytes([141,12,108,0,52]))
    assert saved[-1]['last_g1']['ml']['value']==10800 and updates==[True]
    c._handle_mqtt_message(_topic(),GUID.encode()+bytes([141,12,0,0,0]))
    assert len(updates)==1 and not ctl.stats.failed
