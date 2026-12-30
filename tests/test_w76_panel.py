from test_learn_mode import _make_coordinator,_load_package_module,GUID,OTHER_GUID,_topic
import asyncio,types,pytest,time
# 旧用例统一在这里绑定 G2，通用模块不隐式选择设备。
ha=_load_package_module("w76g2_control","w76g2_control.py")
from functools import partial
from custom_components.robam_roki.dishwasher import controller as ctl, protocol, transport
from custom_components.robam_roki.dishwasher.profiles import W76G2 as g2
class G2Control(ctl.Control):
    door_display=staticmethod(partial(ctl.door_display,g2))
    def __init__(self,*args):
        super().__init__(*args,profile=g2,transport=transport.MQTTTransport(args[1]))
m=types.SimpleNamespace(Control=G2Control, setup=ha.setup, SERVICE=ha.SERVICE,HISTORY=ha.HISTORY,
    request=partial(protocol.request,g2),parse=partial(protocol.parse,g2),Rejected=ctl.Rejected,
    PROGRAMS=g2.PROGRAMS, LEVELS=g2.LEVELS, OPERATIONS=g2.OPERATIONS,COMMON_ACTIONS=g2.ACTIONS-{"power","power_off","start"},
    asyncio=asyncio,time=time,guard=ctl.guard,minutes_until=ctl.minutes_until,snapshot=ctl.snapshot,
    schedule_matches=ctl.schedule_matches,
    **{n:partial(getattr(ctl,n),g2) for n in ("guard_booking","guard_operation","changed","matches","door_display")})
def body(p=1,mode=1,extra=0,fan=0,auto=0):
    return bytes([p,0,mode,0,0]+[0]*10+[fan,0,0,0,0,3,2,1,10,3,1,extra,12,1,auto])
def test_choices():
    for mode,opts in m.PROGRAMS.items():
        for extra in opts:
            cmd,b=m.request("0"*10,"start",mode,extra)
            assert cmd==132 and b[10]==mode and len(b)==(17 if mode==25 else 24 if mode in (2,15) else 21)
            if mode!=25:assert b[20]==extra
            else:assert b[10:]==bytes([25,0,1,0,0,0,0])
    for pair in [(4,3),(4,13),(25,1),(2,12),(15,14),(28,0),(True,0),(4,False)]:
        with pytest.raises(ValueError):m.request("0"*10,"start",*pair)
@pytest.mark.parametrize('key',['door','auto','lock','alarm','reserved','delay','fan','power'])
def test_safety(key):
    v=m.parse(body())
    m.guard(v,'start')
    v[key]=2
    with pytest.raises(ValueError):m.guard(v,'start')
def test_missing():
    for data in [body()[:-1],body()+bytes(4),bytes(21)]:
        with pytest.raises(ValueError):m.parse(data)
def test_routes():
    c=_make_coordinator()
    c.w76g2_panel=m.Control(c.hass,c,GUID,None)
    asyncio.run(c._async_mqtt_poll(c._mqtt))
    assert len(c._mqtt.published)==1
    c._handle_mqtt_message(_topic(),GUID.encode()+bytes([135])+body())
    assert not c.data[GUID]
@pytest.mark.parametrize('scenario',['read','power','ok','wrong','dropped','refused','running','no_confirm','wrong_session','blocked','guard','replay'])
def test_flow(scenario,monkeypatch):
    async def go():
        c=_make_coordinator()
        c.hass.states=types.SimpleNamespace(async_set=lambda *a:None)
        c._last_seen={}
        c.client.user_id="1234567890"
        c.async_schedule_refresh=lambda **kw:None
        saved=[]
        async def save(x):saved.append(x)
        ctl=m.Control(c.hass,c,GUID,types.SimpleNamespace(async_save=save))
        c.w76g2_panel=ctl
        sent=[]
        async def noop(*a):pass
        monkeypatch.setattr(m.asyncio,"sleep",noop)
        def send(packet):
            assert packet[0]==50
            raw=packet[6+len(_topic()):]
            assert raw[:17]==GUID.encode()
            cmd=raw[17];sent.append(cmd)
            assert raw[18:28]==c.client.user_id.encode()
            if cmd==134:
                if len(sent)==1:
                    b=body(0,0) if scenario=='power' else body(2) if scenario=='running' else body(auto=1) if scenario=='guard' else body()
                else:b=body() if scenario=='power' else body(2,1 if scenario=='wrong' else 4,0 if scenario=='dropped' else 14)
            else:b=bytes([int(scenario=='refused')])
            c._handle_mqtt_message(_topic(),GUID.encode()+bytes([cmd+1])+b)
        c._mqtt=types.SimpleNamespace(connected=True,_write_lock=asyncio.Lock(),_writer=types.SimpleNamespace(write=send,drain=noop))
        data=dict(operation=scenario if scenario in ['read','power'] else 'start',mode=4,extra=14,session=ctl.session if scenario!='wrong_session' else 'other',confirmed=scenario!='no_confirm')
        if scenario=='blocked':ctl.block_until=time.monotonic()+1
        if scenario in ['no_confirm','guard','wrong_session','blocked','refused','running']:
            with pytest.raises(ValueError):await ctl.perform(data)
        else:await ctl.perform(data)
        if scenario=='replay':
            ctl.block_until=0
            with pytest.raises(ValueError):await ctl.perform(data)
        assert sent=={'read':[134],'power':[134,128,134],'blocked':[],'wrong_session':[],'no_confirm':[],'guard':[134],'running':[134],'refused':[134,132]}.get(scenario,[134,132,134])
        assert bool(saved)==(scenario not in ('read','blocked','wrong_session','no_confirm'))
        if scenario in ('ok','replay'):assert saved[-1]['records'][-1]['result']=='matched'
        if saved:
            r=saved[-1]["records"][-1]
            assert r['operation']==data['operation']
            if scenario=='refused': assert r['code']==1 and r['result']=='refused'
            if scenario in ('wrong','dropped'): assert r['result']=='mismatch' and r['extra']==14
            if scenario in ('guard','running'): assert r['result']=='blocked' and 'after' not in r
    asyncio.run(go())
@pytest.mark.parametrize('op,prior,value,after',[('pause',2,3,3),('resume',3,2,2),('stop',2,0,0),('stop',3,0,0)])
def test_operation(op,prior,value,after,monkeypatch):
    async def go():
        c=_make_coordinator()
        c.hass.states=types.SimpleNamespace(async_set=lambda *a:None)
        c.client.user_id='0123456789'
        c._last_seen={}
        c.async_schedule_refresh=lambda **kw:None
        saved=[]
        sent=[]
        async def save(obj):saved.append(obj)
        ctl=m.Control(c.hass,c,GUID,types.SimpleNamespace(async_save=save))
        c.w76g2_panel=ctl
        async def noop(*a):pass
        monkeypatch.setattr(m.asyncio,"sleep",noop)
        def send(packet):
            raw=packet[6+len(_topic()):]
            cmd=raw[17]
            sent.append(cmd)
            if cmd==134:
                p=prior if len(sent)==1 else after
                b=body(p,25 if p else 0,auto=2 if p else 0,fan=int(p==2))
            else:
                assert cmd==128 and raw[18:]==b'0123456789'+bytes([value])
                b=bytes([0])
            c._handle_mqtt_message(_topic(),GUID.encode()+bytes([cmd+1])+b)
        c._mqtt=types.SimpleNamespace(connected=True,_write_lock=asyncio.Lock(),_writer=types.SimpleNamespace(write=send,drain=noop))
        data=dict(operation=op,mode=25,expected=prior,session=ctl.session,held=op=='stop')
        await ctl.perform(data)
        assert saved[0]['records'][0]['operation']==op and saved[0]['records'][0]['result']=='matched'
        with pytest.raises(ValueError):await ctl.perform(data)
        assert sent==[134,128,134]
    asyncio.run(go())

@pytest.mark.parametrize('bad', ['mode','power','lock','door','alarm','reserved','delay','auto'])
def test_block_resume(bad):
    v=m.parse(body(3,4))
    v[bad]=1
    with pytest.raises(ValueError):m.guard_operation(v,dict(operation='resume',expected=3,mode=4))
def test_long_press():
    with pytest.raises(ValueError):m.guard_operation(m.parse(body(2,4)),dict(operation='stop',expected=2,mode=4))
    assert not m.changed(m.parse(body(2,4)),'stop',4)
    assert not m.changed(m.parse(body(3,1)),'pause',4)
    assert not m.changed(m.parse(body(0,0,fan=1)),'stop',4)
def test_levels():
    b=bytearray(body())
    b[13:15]=bytes([2,3])
    b[20]+=1
    v=m.parse(bytes(b)+bytes([14,1,0]))
    assert (v['rinse_level'],v['salt_level'],v['liquid_flag'])==(2,3,0)
