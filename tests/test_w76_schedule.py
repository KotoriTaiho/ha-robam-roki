import asyncio,types,pytest
from test_w76_panel import m,body,GUID,_make_coordinator

@pytest.mark.parametrize('mode',[2,15])
def test_app(mode):
    assert m.request("0"*10,"start",mode,0)==(132,b'0000000000'+bytes([mode,0,0,0,0,0,0,2,1,1,0,30,1,16]))

@pytest.mark.parametrize('bad',[0,-1,True,1.1,1441,"30",None,65536])
def test_delay(bad):
    with pytest.raises(ValueError):m.request("0"*10,"schedule",4,0,bad)

def test_window():
    assert m.minutes_until(86400,0)==1440
    assert m.minutes_until(86400,84600)==30
    assert m.minutes_until(86400,86340)==1
    assert m.minutes_until(86400,84601)==29
    for target in [None,1.2,"60",61,0,86460,True]:
        with pytest.raises(ValueError):m.minutes_until(target,0)
    with pytest.raises(ValueError):m.minutes_until(60,1)
    with pytest.raises(ValueError):m.request("0"*10,"schedule",25,0,30)
    with pytest.raises(ValueError):m.request("0"*10,"start",1,0,30)

def test_scheduled_fields():
    b=bytearray(body(2,4))
    b[7]=1;b[9:13]=bytes([44,1,43,1])
    v=m.parse(bytes(b))
    assert (v['reserved'],v['scheduled'],v['delay'])==(1,300,299)
    assert m.schedule_matches(v,4,0,300)
    assert not m.matches(v,4,0)
    for op in ['pause','resume','stop']:
        with pytest.raises(ValueError):m.guard_operation(v,dict(operation=op,mode=4,expected=2,held=True))
    for mode,options in m.PROGRAMS.items():
        if mode==25:continue
        for x in options:
            plain=m.request("1"*10,'start',mode,x)[1]
            cmd,scheduled=m.request("1"*10,'schedule',mode,x,300)
            assert cmd==132 and scheduled==plain[:14]+bytes([1,44,1])+plain[17:]

@pytest.mark.parametrize("case",["ok","ignored","wrong_mode","wrong_extra","wrong_time","no_ack","past","unconfirmed","session","exists","wrong_action","door","alarm","expired_precheck","stale_setting"])
def test_schedule(case,monkeypatch):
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
        now=[84600]
        monkeypatch.setattr(m.time,'time',lambda:now[0])
        async def exchange(action,*args):
            calls.append(action)
            if action=='read':
                if len(calls)==1:
                    v=m.parse(body())
                    v['scheduled']=322
                    if case=='exists':v['reserved']=1
                    if case in ('alarm','door'):v[case]=1
                    if case=='expired_precheck':now[0]=86410
                    return v
                v=m.parse(body(2,4,14))
                v.update(reserved=1,scheduled=30,delay=30)
                if case=='ignored':v.update(reserved=0,delay=0)
                if case=='wrong_mode':v['mode']=3
                if case=='wrong_extra':v['extra']=0
                if case=='wrong_time':v['scheduled']=3
                if case=='stale_setting':v.update(reserved=0,scheduled=322,delay=0)
                return v
            assert action=='schedule' and args==(4,14,30)
            if case=='no_ack':raise TimeoutError()
        ctl.exchange=exchange
        data=dict(operation='start' if case=='wrong_action' else 'schedule',mode=4,extra=14,
                  session='bad' if case=='session' else ctl.session,confirmed=case!='unconfirmed',
                  target=84000 if case=='past' else 86400)
        if case in ('past','unconfirmed','session','wrong_action','exists','door','alarm','expired_precheck'):
            with pytest.raises(ValueError):await ctl.perform(data)
            assert 'schedule' not in calls
        else:
            await ctl.perform(data)
            assert calls==['read','schedule','read']
            r=saved[-1]['records'][-1]
            assert r['result']==('matched' if case=='ok' else 'unconfirmed' if case=='no_ack' else 'mismatch')
            assert r['requested_delay']==30 and r['target']==86400
            assert 'verified_actions' not in saved[-1]
            with pytest.raises(ValueError):await ctl.perform(data)
        assert 'start' not in calls
    asyncio.run(run())
