"""Offline regressions for 1.6.0. No real device, sockets or credentials."""
import asyncio
from types import SimpleNamespace as NS
import pytest
from test_w76_panel import m,GUID,_make_coordinator
from custom_components.robam_roki import w76g2_stats as st
from custom_components.robam_roki.dishwasher import statistics as stats
from functools import partial
from test_w76_panel import g2
Tracker=partial(stats.Tracker,profile=g2)
stage=partial(stats.stage,profile=g2)
measured=partial(stats.measured,profile=g2)

T=1798426600
def status(n):
    return dict(left=n,mode=4 if n else 0,power=2 if n else 0,progress=1,
                temperature_raw=401,alarm=0,fan=0,auto=0,door=0,delay=0,reserved=0,lock=0)
def control():
    c=_make_coordinator()
    c.hass.states=NS(async_set=lambda *args:None)
    async def save(data):pass
    obj=m.Control(c.hass,c,GUID,NS(async_save=save))
    obj.stats=st.Passive(obj,None,None)
    return obj

def test_confirmed_rinses_and_evidence():
    t=Tracker()
    t.observe(status(3),T)
    step=t.dump()['active']['steps'][0]
    assert step['phase']=='漂洗中' and step['progress']==1 and step['temperature_raw']==401
    assert stage(dict(status(3),mode=1))=='漂洗中'
    for mode in [2,3,6,15,26]:
        assert stage(dict(status(3),mode=mode))=='漂洗中'
    assert stage(dict(status(3),progress=0))=='洗涤中'
    assert stage(dict(status(3),mode=15,progress=2))=='烘干中'
    assert '待机'==stage(status(0))

def test_previous_records_are_not_reclassified():
    old={'phase':'漂洗中（推测）','time':T,'progress':1,'temperature_raw':401}
    t=Tracker({'schema':1,'rows':[dict(mode=4,end=T,steps=[old.copy()])]})
    assert t.usage(T)['recent'][0]['steps']==[old]

def test_151_existing_usage_counted_once():
    ev=dict(code=12,length=32,at=T,values=[108,0,52])
    data=dict(schema=1,events=[ev],rows=[dict(mode=4,end=T+19,event=ev)],
              g1_archive=dict(ml=9500,ml_count=1),archived={})
    t=Tracker(data)
    for _ in range(2):
        t=Tracker(t.dump())
        x=t.usage(T+100)
        assert x['monthly']==dict(ml=10800,ml_count=1,wh=520,wh_count=1)
        assert x['total']==dict(ml=20300,ml_count=2,wh=520,wh_count=1)
        assert x['last']['wh']==dict(value=520,at=T)
        assert 'g1' not in x and 'events' not in x

def test_status_source_does_not_repeat_cache(monkeypatch):
    ctl=control()
    props=dict(powerState=2,workMode=4,workProgressState=1,workRemainSeconds=2,alarm=0,reservationSwitch=0,reservationRemainingTime=0)
    c=ctl.c
    c.data={GUID:props}
    monkeypatch.setattr(st,'time',NS(time=lambda:T))
    ctl.stats.update()
    assert ctl.stats.tracker.last==T
    monkeypatch.setattr(st,'time',NS(time=lambda:T+120))
    c.data=dict(c.data,other={'light':0})
    ctl.stats.update()
    assert ctl.stats.tracker.last==T
    c.data[GUID]=dict(props)
    ctl.stats.update()
    assert ctl.stats.tracker.last==T+120

def test_refused_stop_preserves_cycle_and_previous_stop(monkeypatch):
    async def check(prior):
        ctl=control()
        t=ctl.stats.tracker
        for i in range(3):t.observe(status(3-i),T+i*60)
        if prior:t.mark_stop()
        async def exchange(action,*args):
            if action=='read':return status(1)
            assert action=='stop'
            raise m.Rejected(1)
        ctl.exchange=exchange
        with pytest.raises(ValueError):
            await ctl.perform(dict(operation='stop',mode=4,expected=2,held=True,session=ctl.session))
        assert ctl.records[-1]['ack']=='refused'
        t.observe(status(0),T+180)
        t.event(bytes([12,108,0,52]),T+181)
        assert len(t.rows)==int(not prior)
        if not prior:assert t.usage(T+200)['total']['wh']==520
    for prior in (False,True):asyncio.run(check(prior))

def test_idle_and_running_saves(monkeypatch):
    ctl=control()
    saves=[]
    ctl.stats.store=NS(async_delay_save=lambda cb,d:saves.append(cb()['active']))
    for i in range(480):
        monkeypatch.setattr(st,'time',NS(time=lambda:T+30*i))
        ctl.stats.ingest('status',status(0 if i<240 else 120-(i-240)//2))
        if i==239: assert not saves
    assert 1<len(saves)<=82
    ctl.stats.ingest('status',status(0))
    assert saves[-1] is None and len(ctl.stats.tracker.rows)==1

def test_no_background_diagnostics_and_separate_history():
    ctl=control()
    for code in [11,13,16,21]:
        ctl.stats.ingest("event",bytes([code,1,2,3]))
    assert not ctl.stats.tracker.events
    assert set(ctl.history("records"))=={"records","save_failed"}
    assert set(ctl.history("usage"))=={"usage"}
    assert set(ctl.history())=={"records","usage","save_failed"}

def test_archive_tags_not_recomputed():
    ctl=control()
    ctl.restore(dict(verified=['1/0'],records=[dict(operation='power')]))
    calls=[]
    async def save(data):calls.append(data)
    ctl.store.async_save=save
    asyncio.run(ctl.remember(dict(operation='start',ack='ok',phase='done',result='matched',mode=4,extra=0)))
    assert calls[0]['verified']==['1/0'] and len(calls[0]['records'])==2
    ctl.hass.states.async_set=lambda *args:calls.append(args[2])
    ctl.publish_state()
    assert 'verified' not in calls[-1] and 'level_evidence' not in calls[-1]

def test_legacy_high_byte():
    ev=dict(code=12,at=T,length=32,values=[108,0,255])
    t=Tracker(dict(schema=1,rows=[dict(mode=1,event=ev,end=T)],events=[ev]))
    assert t.usage(T)['total']['wh']==2550

def test_terminal_during_pending_stop():
    obj=control()
    t=obj.stats.tracker
    for i in range(3):t.observe(status(3-i),T+i*60)
    token=obj.stats.begin_stop()
    t.observe(status(0),T+180)
    t.event(bytes([12,108,0,52]),T+182)
    assert not t.rows
    obj.stats.reject_stop(token)
    assert t.usage(T+183)['total']['ml']==10800

def test_reboot_after_final_minute(monkeypatch):
    from copy import deepcopy
    ctl=control()
    saves=[]
    ctl.stats.store=NS(async_delay_save=lambda cb,d:saves.append(deepcopy(cb())))
    for i,n in enumerate([5,5,4,4,3,3,2,2,1]):
        monkeypatch.setattr(st,'time',NS(time=lambda:T+i*30))
        ctl.stats.ingest('status',status(n))
    t=Tracker(saves[-1])
    t.observe(status(0),T+300)
    t.event(bytes([12,108,0,52]),T+304)
    assert t.usage(T+305)['total']['wh']==520
    ctl.stats.ingest('status',dict(status(1),alarm=1))
    assert saves[-1]['active']['fault'] is True

def test_door_transition_evidence_without_poll_log():
    t=Tracker()
    for i,auto in enumerate([0,0,3,3,0]):
        t.observe(dict(status(12),mode=15,progress=2,auto=auto),T+i*10)
    steps=t.usage(T+50)['active']['steps']
    assert [s['auto'] for s in steps]==[0,3,0]
    assert all(s['phase']=='烘干中' for s in steps)
    assert stage(dict(status(1),progress=2))=='运行中'

def test_control_snapshots_keep_alarm_fields():
    state=dict(status(1),salt=1,rinse=0,liquid_flag=1)
    record=m.snapshot(state)
    assert (record['salt'],record['rinse'],record['liquid_flag'])==(1,0,1)

def test_rejected_stop_does_not_change_next_cycle():
    ctl=control()
    t=ctl.stats.tracker
    for i in range(3):t.observe(status(3-i),T+60*i)
    token=ctl.stats.begin_stop()
    t.event(bytes([12,108,0,52]),T+175)
    t.observe(status(0),T+180)
    t.observe(status(35),T+181)
    ctl.stats.reject_stop(token)
    assert t.active['left']==35 and t.usage(T+182)['total']['ml_count']==1

def test_accepted_or_unresolved_stop_never_counts():
    ctl=control()
    t=ctl.stats.tracker
    for i in range(3):t.observe(status(3-i),T+60*i)
    ctl.stats.begin_stop()
    t.observe(status(0),T+180)
    t.event(bytes([12,108,0,52]),T+181)
    assert not Tracker(t.dump()).usage(T+200)['total']
