"""Offline status sequences. Never import an HA client or use a live broker."""
import asyncio
import types
import pytest
from test_w76_panel import m, body, GUID, _make_coordinator


@pytest.mark.parametrize("scenario", [
    "precheck_timeout", "ack_missing", "report_timeout", "both_missing",
    "refused", "unchanged", "late_pause", "program_changed", "alarm",
    "resume", "stop_after_timeout", "fan_still_running",
])
def test_operation_readback(scenario, monkeypatch):
    async def run(scenario=scenario):
        c = _make_coordinator()
        c.hass.states = types.SimpleNamespace(async_set=lambda *args: None)
        c.async_schedule_refresh = lambda **kwargs: None
        saved, calls = [], []

        async def save(data):
            saved.append(data)

        async def noop(*args):
            pass

        ctl = m.Control(c.hass, c, GUID, types.SimpleNamespace(async_save=save))
        monkeypatch.setattr(m.asyncio, "sleep", noop)
        stop = scenario in ("stop_after_timeout", "fan_still_running")
        op = "stop" if stop else ("resume" if scenario == "resume" else "pause")
        mode = 25 if stop or scenario == "both_missing" else 4
        before = 3 if op == "resume" else 2

        async def exchange(action, *args):
            calls.append(action)
            if action != "read":
                if scenario in ("ack_missing", "both_missing"):
                    raise TimeoutError()
                if scenario == "refused":
                    raise m.Rejected(2)
                return
            if len(calls) == 1:
                if scenario == "precheck_timeout":
                    raise TimeoutError()
                return m.parse(body(before, mode, auto=2 if mode == 25 else 0))
            if scenario in ("both_missing", "report_timeout"):
                raise TimeoutError()
            if scenario == "unchanged" or (scenario == "late_pause" and len(calls) == 3):
                return m.parse(body(2, mode))
            if stop:
                return m.parse(body(0, 0, fan=int(scenario == "fan_still_running")))
            v = m.parse(body(m.OPERATIONS[op], 1 if scenario == "program_changed" else mode))
            v["alarm"] = int(scenario == "alarm")
            return v

        ctl.exchange = exchange

        def data():
            return dict(operation=op, mode=mode, expected=before,
                        session=ctl.session, held=stop)

        if scenario == "stop_after_timeout":
            scenario = "both_missing"
            op = "pause"
            with pytest.raises(ValueError):
                await ctl.perform(data())
            assert calls == ["read", "pause", "read"] and saved[-1]["records"][-1]["result"]=="timeout"
            calls.clear()
            op, scenario = "stop", "stop_after_timeout"
        initial = data()
        if scenario in ("precheck_timeout", "report_timeout", "both_missing", "refused"):
            with pytest.raises(ValueError):
                await ctl.perform(initial)
        else:
            await ctl.perform(initial)
        assert calls[0] == "read"
        assert calls.count(op) == int(scenario != "precheck_timeout")
        assert not ctl.lock.locked()
        if scenario == "precheck_timeout":
            assert ctl.session == initial["session"]
        else:
            assert ctl.session != initial["session"]
            with pytest.raises(ValueError):
                await ctl.perform(initial)
            assert calls.count(op) == 1
        verified = scenario in ("resume", "stop_after_timeout", "late_pause")
        assert saved and (saved[-1]["records"][-1]["result"]=="matched")==verified
        r=ctl.records[-1]
        assert r["operation"]==op and r["mode"]==mode
        if scenario=="precheck_timeout":assert r["ack"]=="none" and "before" not in r
        if scenario=="both_missing":assert r["ack"]=="timeout" and "after" not in r
        if scenario=="refused":assert r["ack"]=="refused" and r["code"]==2
        if scenario=="report_timeout":assert r["ack"]=="ok" and "after" not in r
        if scenario=="stop_after_timeout":assert len(ctl.records)==2
        assert 'verified_actions' not in saved[-1]
        if scenario == "ack_missing":
            assert "未收到回执" in ctl.note

    asyncio.run(run())


def test_retention():
    async def go():
        saved=[]
        async def save(data):
            saved.append(data)
        c=_make_coordinator()
        ctl=m.Control(c.hass,c,GUID,types.SimpleNamespace(async_save=save))
        ctl.restore({"verified":["1/0","stop/25"]})
        assert ctl.history()["records"]==[]
        for t in range(52):
            await ctl.remember({"time":t,"operation":"power"})
        other=m.Control(c.hass,c,GUID,None)
        other.restore(saved[-1])
        assert [row["time"] for row in other.history()["records"]]==list(range(51,1,-1))
        assert saved[-1]["verified"]==["1/0","stop/25"]
        assert not other.save_failed
        await other.remember({"time":52})
        assert other.save_failed and other.history()["records"][0]["time"]==52
        assert len(other.records)==50
    asyncio.run(go())

@pytest.mark.parametrize("with_stats",[False,True])
def test_admin_read_only(monkeypatch,with_stats):
    import sys
    ns=types.SimpleNamespace
    store=types.ModuleType("homeassistant.helpers.storage")
    async def load():
        return {"verified":["1/0","stop/25"],"records":[{"operation":"power","time":12}]}
    store.Store=lambda *args:ns(async_load=load)
    monkeypatch.setitem(sys.modules,store.__name__,store)
    monkeypatch.setattr(sys.modules["homeassistant.core"],"callback",lambda f:f,raising=False)
    monkeypatch.setattr(sys.modules["homeassistant.core"],"SupportsResponse",ns(ONLY="only"),raising=False)
    monkeypatch.setattr(sys.modules["homeassistant.exceptions"],"HomeAssistantError",PermissionError,raising=False)
    handlers={}
    callbacks=[]
    states=[]
    def register(domain,name,handler,**kw):
        if name==m.HISTORY:assert kw["supports_response"]=="only"
        handlers[name]=handler
    async def get_user(uid):
        return ns(is_admin=uid!="viewer",is_active=uid!="disabled")
    services=ns(has_service=lambda *args:False,async_register=register,async_remove=lambda domain,name:handlers.pop(name))
    hass=ns(services=services,states=ns(async_set=lambda *args:states.append(args),async_remove=lambda *args:None),auth=ns(async_get_user=get_user))
    c=ns(mqtt_device_ids=[GUID],device_info_for=lambda g:dict(dc="RXWJ",dt="W76G2"))
    listeners=[]
    if with_stats:
        def listen(f):
            listeners.append(f)
            return lambda:listeners.remove(f)
        c.async_add_listener=listen
        c.data={GUID:dict(powerState=0,workMode=0,fanSwitch=0)}
    entry=ns(entry_id="local",async_on_unload=callbacks.append)
    async def go():
        # 入口放行整个 RXWJ 系列，未登记型号与多目标均不能注册单机服务。
        for ids,model in (([GUID],"W76G1"),([GUID,"SECOND"],"W76G2")):
            other=ns(mqtt_device_ids=ids,device_info_for=lambda g,dt=model:dict(dc="RXWJ",dt=dt))
            await m.setup(hass,entry,other)
            assert not handlers and not states and not hasattr(other,"w76g2_panel")
        # 第二个账号在存储载入期间完成绑定时，不抢占全局服务或注册回调。
        occupied=iter([False,False,True])
        services.has_service=lambda *args:next(occupied)
        await m.setup(hass,entry,c)
        assert not handlers and not callbacks and not hasattr(c,"w76g2_panel")
        services.has_service=lambda *args:False
        await m.setup(hass,entry,c)
        assert set(handlers)=={m.HISTORY,m.SERVICE}
        assert states[-1][2]["history_count"]==1 and "records" not in states[-1][2]
        for uid in (None,"viewer","disabled"):
            for name in handlers:
                with pytest.raises(PermissionError):
                    await handlers[name](ns(context=ns(user_id=uid),service=name))
        reply=await handlers[m.HISTORY](ns(context=ns(user_id="admin"),service=m.HISTORY))
        if with_stats:
            assert reply.pop("usage")["total"]=={}
            assert states[-1][2]["wash"]["phase"]=="待机"
            assert len(listeners)==1
        assert reply=={"records":[{"operation":"power","time":12}],"save_failed":False}
        assert len(states) in (1,2)
        for fn in callbacks:fn()
        assert not listeners
        assert not handlers
    asyncio.run(go())

@pytest.mark.parametrize("field",["mode","left","power","door","auto","reserved","delay","alarm","lock","fan"])
def test_post_wash_fan(field):
    v=m.parse(body(0,0,fan=1))
    m.guard(v,"power")
    v[field]=2 if field=="fan" else 1
    with pytest.raises(ValueError):
        m.guard(v,"power")
    with pytest.raises(ValueError):
        m.guard(m.parse(body(1,1,fan=1)),"start")

@pytest.mark.parametrize("scenario",["ready","fan","open","running","paused","already_off","reserved","delay","lock","auto","alarm","stale","pending","unconfirmed","failed","refused"])
def test_ready_off(scenario,monkeypatch):
    async def run():
        c=_make_coordinator()
        c.hass.states=types.SimpleNamespace(async_set=lambda *a:None)
        c.async_schedule_refresh=lambda **kw:None
        calls=[]
        saved=[]
        async def save(obj):saved.append(obj)
        async def noop(*a):pass
        ctl=m.Control(c.hass,c,GUID,types.SimpleNamespace(async_save=save))
        monkeypatch.setattr(m.asyncio,'sleep',noop)
        ctl.restore({'verified':['1/0','stop/25']})
        v=m.parse(body(1,1))
        v.update(left=9000,minutes=150)
        if scenario in ('reserved','delay','lock','alarm','auto','fan'):v[scenario]=1
        if scenario=='open':v['door']=1
        if scenario in ('running','paused','already_off'):v['power']={'running':2,'paused':3,'already_off':0}[scenario]
        if scenario=='pending':ctl.start_pending_until=float('inf')
        ctl.block_until=float('inf')  # just switched on
        async def exchange(action,*args):
            calls.append(action)
            if action=='read':
                if len(calls)==1 or scenario=='failed':return v
                return m.parse(body(0,0,fan=int(scenario=='fan')))
            assert action=='power_off'
            assert m.request('0'*10,action)==(128,b'0000000000'+bytes([0]))
            if scenario=='unconfirmed':raise TimeoutError()
            if scenario=='refused':raise m.Rejected(1)
        ctl.exchange=exchange
        data={'operation':'power_off','session':'bad' if scenario=='stale' else ctl.session}
        if scenario in ('ready','open','fan','failed','unconfirmed'):
            await ctl.perform(data)
            assert calls[:3]==['read','power_off','read'] and calls.count('power_off')==1
            assert saved[-1]['records'][-1]['result']=={'failed':'mismatch','unconfirmed':'unconfirmed'}.get(scenario,'matched')
            assert 'mode' not in ctl.records[-1]
            with pytest.raises(ValueError):await ctl.perform(data)
            assert calls.count('power_off')==1
        else:
            with pytest.raises(ValueError):await ctl.perform(data)
            assert calls==([] if scenario in ('stale','pending') else ['read','power_off'] if scenario=='refused' else ['read'])
        assert not saved or saved[-1]['verified']==['1/0','stop/25']
        assert 'start' not in calls and 'stop' not in calls
    asyncio.run(run())
