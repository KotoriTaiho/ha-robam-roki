"""Offline reservation management checks for the W76G2."""
import asyncio
import types
import pytest
from test_w76_panel import m,body,GUID,_make_coordinator

def booked():
    return dict(m.parse(body(2,2)),scheduled=60,reserved=1,delay=58,left=5880,minutes=98)

@pytest.mark.parametrize("op,n",[("start_now",2),("cancel_schedule",0)])
def test_app_frame(op,n):
    assert m.request("0"*10,op)==(128,b"0000000000"+bytes([n,1,30,1,16]))

@pytest.mark.parametrize("op",["start_now","cancel_schedule"])
@pytest.mark.parametrize("changes",[
    dict(power=0),dict(mode=15),dict(extra=14),dict(delay=0),dict(delay=1),
    dict(delay=55),dict(delay=59),dict(reserved=0),dict(alarm=1),dict(lock=1),
    dict(scheduled=61),dict(power=3),dict(reserved=0,delay=0,left=98),
])
def test_stale(op,changes):
    data=dict(operation=op,mode=2,extra=0,delay=58,scheduled=60)
    m.guard_booking(booked(),data)
    with pytest.raises(ValueError):m.guard_booking(dict(booked(),**changes),data)

def test_residual():
    v=dict(booked(),power=0,mode=0,left=0)
    assert not m.schedule_matches(v,0,0,60)
    m.guard(v,'power')
    with pytest.raises(ValueError):m.guard(dict(v,power=1),'start')
    with pytest.raises(ValueError):m.guard(dict(v,alarm=1),'power')
    with pytest.raises(ValueError):m.guard(dict(v,door=1),'power')
    with pytest.raises(ValueError):m.guard(dict(v,scheduled=0),'power')
    assert not m.schedule_matches(dict(booked(),delay=0),2,0,60)

@pytest.mark.parametrize("op",["start_now","cancel_schedule"])
@pytest.mark.parametrize("case",["ok","residual","missing_ack","refused","same","late","changed","event","expired","stale_session","unconfirmed","alarm","replaced","invalid","door","auto","fan"])
def test_flows(monkeypatch,op,case):
    async def run():
        c=_make_coordinator()
        c.hass.states=types.SimpleNamespace(async_set=lambda *a:None)
        c.async_schedule_refresh=lambda **kw:None
        calls=[]; saved=[]
        async def noop(*a):pass
        async def save(obj):saved.append(obj)
        ctl=m.Control(c.hass,c,GUID,types.SimpleNamespace(async_save=save))
        monkeypatch.setattr(m.asyncio,"sleep",noop)
        cancel=op=="cancel_schedule"
        async def exchange(action,*args):
            calls.append(action)
            if action=="read":
                v=booked()
                if len(calls)==1:
                    if case=="event":ctl.interrupt+=1
                    if case=="expired":v.update(delay=0,reserved=0,left=98)
                    if case=="replaced":v.update(mode=15)
                    if case in ["door","auto","fan","alarm"]:v[case]=1
                    return v
                if case=="same" or (case=="late" and len(calls)==3):return v
                if case!="residual":v.update(reserved=0,delay=0)
                if cancel:v.update(power=0,mode=0,left=0)
                else:v.update(left=98)
                if case=="changed":v.update(mode=4)
                return v
            assert action==op
            if case=="missing_ack":raise TimeoutError
            if case=="refused":raise m.Rejected(4)
        ctl.exchange=exchange
        data=dict(operation=op,mode=2,extra=0,delay=58,scheduled=60,confirmed=case!="unconfirmed",
                  session="old" if case=="stale_session" else ctl.session)
        if case=="invalid":data["delay"]=True
        if case in ("unconfirmed","stale_session","expired","replaced","event","alarm","invalid") or (not cancel and case in ("door","auto","fan")):
            with pytest.raises(ValueError):await ctl.perform(data)
            assert not calls or calls==["read"]
            if saved:assert saved[0]["records"][0]["result"]=="blocked"
            return
        if case=="refused":
            with pytest.raises(ValueError) as err:await ctl.perform(data)
            assert isinstance(err.value.__cause__,m.Rejected)
            assert saved[0]["records"][0]["code"]==4
            expected="refused"
        else:
            await ctl.perform(data)
            expected="unconfirmed" if case=="missing_ack" else "mismatch" if case in ("same","changed") or (case=="residual" and not cancel) else "matched"
        row=saved[0]["records"][0]
        assert row["result"]==expected
        assert row["operation"]==op and row["before"]["delay"]==58
        assert 'verified_actions' not in saved[0] and 'verified' not in saved[0]
        with pytest.raises(ValueError):await ctl.perform(data)
        assert [x for x in calls if x!="read"]==[op]
    asyncio.run(run())
