"""Common action evidence and detailed control history are independent."""
import asyncio
import copy
import types
import pytest
from test_w76_panel import m, GUID, _make_coordinator

def row(op):
    return dict(operation=op,ack='ok',phase='done',result='matched',mode=26,extra=1,
                before=dict(power=1),after=dict(power=2,mode=26,extra=1,reserved=1,delay=59))

def make(saved=None):
    c=_make_coordinator()
    async def save(data):
        saved.append(copy.deepcopy(data))
    return m.Control(c.hass,c,GUID,types.SimpleNamespace(async_save=save))

def test_restore_independent():
    legacy=['1/0','25/0','pause/29','resume/29','stop/25','stop/29',
            'cancel_schedule/26/1','start_now/26/0']
    old=dict(verified=legacy,records=[row('schedule')])
    original=copy.deepcopy(old)
    ctl=make()
    ctl.restore(old)
    assert ctl.history()['records']==old['records']
    assert old==original and ctl.records==old['records']

@pytest.mark.parametrize('op',sorted(m.COMMON_ACTIONS))
def test_one_success_only_one_action(op):
    async def run():
        saves=[]
        ctl=make(saves)
        for changes in [dict(result='mismatch'),dict(ack='timeout'),dict(result='unconfirmed'),
                        dict(phase='guard'),dict(ack='refused'),dict(after=None)]:
            await ctl.remember(dict(row(op),**changes))
        assert [r['ack'] for r in ctl.records][1]=='timeout'
        await ctl.remember(row(op))
        await ctl.remember(dict(row(op),mode=3,extra=0,result='blocked'))
        assert 'verified_actions' not in saves[-1]
        assert ctl.records[-1]['mode']==3 and ctl.records[-1]['result']=='blocked'
        assert ctl.records[-2]['mode']==26 and ctl.records[-2]['extra']==1
        for n in range(51):await ctl.remember(dict(operation="read",time=n))
        fresh=make()
        fresh.restore(saves[-1])
        assert 'verified' not in saves[-1]
        assert len(fresh.records)==50 and fresh.records[0]['time']==1
    asyncio.run(run())

def test_no_confusion():
    c=make()
    c.restore(dict(verified=['25/0','2/0','stop/25','cancel_schedule/26/1'],
                   records=[row('power_off'),row('start'),dict(row('schedule'),ack='timeout')]))
    assert [r['operation'] for r in c.history()['records']]==['schedule','start','power_off']
