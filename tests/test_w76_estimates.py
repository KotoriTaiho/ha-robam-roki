"""W76G2 estimates must never become progress readings."""
import json
import pytest
from test_w76_slim import st, status, T, Tracker, stage, stats

def wash(n=65, **changes):
    return {**status(n), "mode":2, "progress":None, **changes}

@pytest.mark.parametrize("mode", [1,2,3,4,5,6,15,26])
def test_status_never_depends_on_minutes_or_temperature(mode):
    for code in (None,0,1,2,3,255):
        label={0:"洗涤中",1:"漂洗中",2:"烘干中"}.get(code,"运行中")
        if mode==4 and code==2:label="运行中"
        if mode==5 and code==1:label="洗涤或漂洗"
        t=Tracker()
        for i,n in enumerate([125,92,73,55,37,18,12,1]):
            t.observe(wash(n,mode=mode,progress=code,temperature_raw=[650,220,490,None][i%4]),T+i*60)
            assert t.label==label
        assert len(t.active["steps"])==1
        assert t.active["steps"][0]["progress"]==code

@pytest.mark.parametrize("v", [dict(power=3),dict(power=0),dict(reserved=1),dict(delay=1),
    dict(alarm=1),dict(alarm=None),dict(left=0),dict(left=1440),dict(progress=255),dict(progress=3),
    *[dict(mode=m) for m in (1,4,5,15,25,27,28,29,99)]])
def test_no_clock_outside_running_candidates(v):
    assert stage(wash(**v)) not in ("洗涤中","漂洗中","烘干中")

def test_log_both_sides_and_only_changes():
    t=Tracker()
    for i,n in enumerate([98,97,74,73,72,71,70,56,55,54,53,52,2,1]):
        t.observe(wash(n,progress=0 if n>70 else 1 if n>53 else 2,extra=0,minutes=98),T+i*60)
        if i==3:t=Tracker(json.loads(json.dumps(t.dump())))
    t.observe(status(0),T+850)
    row=t.usage(T+860)["recent"][0]
    assert "plan" not in row and row["extra"]==0 and row["minutes"]==98
    assert [(s['left'],s['progress']) for s in row["steps"]]==[(98,0),(70,1),(53,2)]
    assert "时间推测" not in str(row)
    assert t.usage(T+860)["total"]=={}

def test_fan_onset_only_on_observed_drying_edge():
    t=Tracker()
    for i,f in enumerate([0,0,1,1,1]):
        t.observe(wash(46-i,mode=1,progress=2,fan=f),T+60*i)
    assert [s['time'] for s in t.active['steps']]==[T,T+120]
    assert "expected" not in t.active['steps'][0] and "plan" not in t.active

def test_cloud_option():
    t=Tracker()
    props=dict(powerState=2,workMode=3,workProgressState=0,workRemainSeconds=135,alarm=0,
               reservationSwitch=0,reservationRemainingTime=0,additionalFunction=[3],setWorkTime=135)
    t.observe(st.cloud(props),T)
    assert t.active["extra"]==3 and t.active["minutes"]==135

def test_no_module_is_a_valid_configuration(monkeypatch):
    assert stats.phase_module("unknown") is None
    monkeypatch.setitem(stats.PHASE_MODULES,"W76G2",".absent")
    assert stats.phase_module("W76G2") is None
    t=Tracker(estimate=stats.phase_module("W76G2"))
    t.observe(wash(mode=1,progress=1),T)
    assert t.label=="漂洗中" and not t.hint and "inference" not in t.active

def test_broken_module_does_not_mutate_control_or_usage():
    def fail(v, state, now):
        v["progress"]=2
        state["bad"]=object()
        raise RuntimeError
    t=Tracker(estimate=fail)
    for i in range(3):
        t.observe(wash(3-i,mode=1,progress=1),T+60*i)
    assert t.estimate is None and t.label=="漂洗中" and t.previous["progress"]==1
    t.observe(status(0),T+180)
    t.event(bytes([12,108,0,52]),T+181)
    assert t.usage(T+181)["total"]["ml"]==10800
    json.dumps(t.dump())

@pytest.mark.parametrize("mode,step,hint",[(1,0,"主洗"),(5,1,"漂洗"),(2,0,None),(3,1,None),(6,0,None),(26,1,None),(4,1,None),(15,1,None)])
def test_module_does_not_replace_stage(mode,step,hint):
    module=stats.phase_module("W76G2")
    assert callable(module)
    t=Tracker(estimate=module)
    for i,temp in enumerate([470,210,320,401]):
        v=wash(110-i,mode=mode,progress=step,temperature_raw=temp)
        t.observe(v,T+30*i)
        assert t.label==stage(v) and t.previous["progress"]==step
        if i==1:
            t=Tracker(json.loads(json.dumps(t.dump())),module)
            assert t.label=="未知" and t.hint is None
    assert t.hint==hint and t.active["steps"][-1].get("hint")==hint
    t.observe(dict(v,power=3),T+120)
    assert t.label=="已暂停" and not t.hint

def test_opening_hint_is_an_edge_not_door_state():
    t=Tracker(estimate=stats.phase_module("W76G2"))
    for i,fan in enumerate([1,0,1,1,0]):
        t.observe(wash(46-i,mode=1,progress=2,fan=fan),T+60*i)
        assert bool(t.hint)==(i in (2,3))
        assert t.label=="烘干中"
    assert len(t.active['steps'])==4
    assert "开门时间约" in t.active["steps"][2]["hint"]
