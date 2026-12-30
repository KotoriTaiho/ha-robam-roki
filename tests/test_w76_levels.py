"""Offline G2 setting packets, state gates, history and restoration of evidence."""
import asyncio,types,pytest
from test_w76_panel import m,body,GUID,_make_coordinator,_topic

@pytest.mark.parametrize("action,key,limit",[("set_rinse",2,6),("set_salt",1,8),("set_detergent",6,8)])
def test_level_encodings(action,key,limit):
    for value in range(limit+1):
        assert m.request("0"*10,action,level=value)==(136,b'0000000000'+bytes([1,key,1,value]))
    for value in [-1,limit+1,True,None,"3",3.1]:
        with pytest.raises(ValueError):m.request("0"*10,action,level=value)
    with pytest.raises(ValueError):m.request("0"*10,"set_unknown",level=3)

@pytest.mark.parametrize('action,key,expected,new',[('set_salt',1,3,8),('set_rinse',2,4,0),('set_detergent',6,3,0),('set_detergent',6,0,8)])
@pytest.mark.parametrize('case',['ok','late','wrong','other','rc','inactive','expired','stale','nochange','power','door','auto','alarm','fan','lock','mode','delay','left','reserved','malformed','extra','no_ack','running_after'])
def test_setting(action,key,expected,new,case,monkeypatch):
    async def run():
        c=_make_coordinator()
        c.hass.states=types.SimpleNamespace(async_set=lambda *a:None)
        c._last_seen={}
        c.client.user_id="1234567890"
        c.async_schedule_refresh=lambda **kw:None
        saved=[];sent=[]
        async def save(x):saved.append(x)
        ctl=m.Control(c.hass,c,GUID,types.SimpleNamespace(async_save=save))
        c.w76g2_panel=ctl
        async def noop(*a):pass
        monkeypatch.setattr(m.asyncio,"sleep",noop)
        index={1:14,2:13,6:-1}[key]
        faults=dict(power=0,lock=1,mode=2,left=3,reserved=7,delay=11,fan=15,door=16,alarm=19)
        def send(packet):
            raw=packet[6+len(_topic()):]
            cmd=raw[17];sent.append(cmd)
            assert raw[:17]==GUID.encode() and raw[18:28]==c.client.user_id.encode()
            if cmd==134:
                b=bytearray(body(0,0,auto=int(case=='auto')))
                b[13:15]=bytes([4,3])
                b[20]+=1
                b.extend([15,1,expected if key==6 else 3])
                if len(sent)==1:
                    if case in faults:b[faults[case]]=1
                    if case=='stale':b[index]=2
                else:
                    if case!='wrong' and not (case=='late' and len(sent)==3):b[index]=new
                    if case=='other':b[13 if key==6 else -1]=2
                    if case=='running_after':b[0]=2
            else:
                assert cmd==136 and raw[28:]==bytes([1,key,1,new])
                if case=='no_ack':ctl.transport.pending[1].set_exception(TimeoutError());return
                b=bytes([int(case=='rc')])
            c._handle_mqtt_message(_topic(),GUID.encode()+bytes([cmd+1])+bytes(b))
        c._mqtt=types.SimpleNamespace(connected=True,_write_lock=asyncio.Lock(),_writer=types.SimpleNamespace(write=send,drain=noop))
        data=dict(operation=action,session='bad' if case=='expired' else ctl.session,confirmed=case!='inactive',
                  expected=expected,level=expected if case=='nochange' else True if case=='malformed' else new)
        if case=='extra':data['mode']=25
        if case in ['inactive','expired','nochange','malformed','extra']:
            with pytest.raises(ValueError):await ctl.perform(data)
            assert not sent
            return
        if case in faults or case in ['auto','stale','rc']:
            with pytest.raises(ValueError):await ctl.perform(data)
            assert sent==([134,136] if case=='rc' else [134])
            expected_result='refused' if case=='rc' else 'blocked'
        else:
            await ctl.perform(data)
            assert sent.count(136)==1 and sent[0]==sent[-1]==134
            expected_result='matched' if case in ['ok','late'] else 'unconfirmed' if case=='no_ack' else 'mismatch'
            with pytest.raises(ValueError):await ctl.perform(data)
        assert saved and len(saved)==1
        r=saved[-1]['records'][-1]
        assert (r['result'],r['expected'],r['level'])==(expected_result,expected,new)
        if expected_result=='matched':
            assert r['after'][m.LEVELS[action][1]]==new
        restored=m.Control(c.hass,c,GUID,None)
        restored.restore(saved[-1])
        assert restored.history()['records'][0]==r and "level_evidence" not in saved[-1]
    asyncio.run(run())
