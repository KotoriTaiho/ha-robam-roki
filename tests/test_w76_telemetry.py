"""Read-only W76G2 telemetry, using anonymized 135 bodies."""
import pytest
from test_w76_panel import m

# Synthetic frames with different TLV offsets. Unrelated fields are zero.
_HEADER = bytes(20)
_TAIL = bytes([2,2,0,0, 3,1,0, 11,5,0,0,0,0,0, 12,1,0, 13,1,0, 14,1,0])
DRY = _HEADER + bytes([11,1,2,210,1]) + _TAIL + bytes([10,1,2, 15,1,3, 16,1,0, 19,1,0])
DOSE = _HEADER + bytes([10,1,2,227,0]) + _TAIL + bytes([15,1,5, 16,1,0, 19,1,0])
PROPS = dict(powerState=2,workMode=5,workProgressState=2,doorLockState=0,automaticDoorState=0,
             workRemainSeconds=14,fanSwitch=1,automaticVentilationSwitch=0,alarm=0,
             reservationSwitch=0,reservationRemainingTime=0)

def test_offsets_vary():
    a,b=m.parse(DRY),m.parse(DOSE)
    assert (a['temperature_raw'],a['progress'],a['detergent_level'])==(466,2,3)
    assert (b['temperature_raw'],b.get('progress'),b['detergent_level'])==(227,None,5)
    assert a['auto']==a['door']==a['liquid_flag']==0
    assert m.snapshot(a)['detergent_level']==3
    assert set(m.LEVELS)=={'set_rinse','set_salt','set_detergent'}
    assert m.request('0'*10,'set_detergent',level=4)==(136,b'0000000000'+bytes([1,6,1,4]))

@pytest.mark.parametrize('n',range(10))
def test_dose(n):
    b=bytearray(DOSE)
    b[50]=n
    assert m.parse(b)['detergent_level']==(n if n<=8 else None)

def test_duplicate_and_missing():
    b=bytearray(DOSE)
    b[20]+=1
    b.extend([15,1,1])
    assert m.parse(b)['detergent_level'] is None
    b[20]-=2
    del b[48:51]
    del b[-3:]
    assert 'detergent_level' not in m.parse(b)

@pytest.mark.parametrize("changes,expected",[
    ({},'烘干中 · 门位未确认'),({'workRemainSeconds':36},'烘干中 · 门位未确认'),
    ({'fanSwitch':0},'烘干中 · 门位未确认'),({'automaticVentilationSwitch':1},'烘干中 · 门位未确认'),
    ({'powerState':0,'workMode':0,'workRemainSeconds':0},'已关闭'),
    ({'workMode':15},'烘干中 · 门位未确认'),
    ({'powerState':3},'已关闭'),({'reservationSwitch':1},'已关闭'),({'reservationRemainingTime':2},'已关闭'),
    ({'workMode':4},'已关闭'),({'workMode':25},'已关闭'),({'workMode':27},'已关闭'),({'workMode':29},'已关闭'),
    ({'alarm':1},'已关闭'),({'workProgressState':1},'已关闭'),({'workRemainSeconds':0},'已关闭'),
    ({'doorLockState':1},'已打开'),({'automaticDoorState':1},'正在开门'),
    ({'automaticDoorState':2},'自动门已打开'),({'automaticDoorState':3},'正在关门（推测）'),
    ({'automaticDoorState':None},'门位未知')])
def test_hint(changes,expected):
    props={**PROPS,**changes}
    initial=dict(props)
    assert m.Control.door_display(props)==expected
    assert props==initial
    assert m.door_display({k:str(v) for k,v in props.items()})==expected

def test_hint_is_scoped(monkeypatch):
    from types import SimpleNamespace
    import sys
    helpers=sys.modules["homeassistant.helpers.update_coordinator"]
    if not hasattr(helpers,"CoordinatorEntity"):
        class Base:
            def __class_getitem__(cls,key):return cls
        monkeypatch.setattr(helpers,"CoordinatorEntity",Base,raising=False)
    from custom_components.robam_roki.sensor import RokiDriverSensor
    panel=SimpleNamespace(g='g2',door_display=m.door_display)
    obj=SimpleNamespace(coordinator=SimpleNamespace(w76g2_panel=panel),
                        properties=PROPS,_device_id='g2',
                        spec=SimpleNamespace(key='door_hint',value_fn=lambda _: 'original'))
    read=RokiDriverSensor.native_value.fget
    assert read(obj)=='烘干中 · 门位未确认'
    obj._device_id='other'
    assert read(obj)=='original'
    obj._device_id='g2'
    obj.spec.key='other'
    assert read(obj)=='original'

    from custom_components.robam_roki.sensor import W76Measurement
    obj.key="water_temperature"
    obj.properties=dict(PROPS,currentWaterTemp=466)
    assert W76Measurement.native_value.fget(obj)==46.6
    assert obj.properties['currentWaterTemp']==466
    obj.key="wash_phase"
    panel.stats=SimpleNamespace(live=lambda:dict(power=2,mode=5,progress=2,phase='烘干中'))
    assert W76Measurement.native_value.fget(obj)=='烘干中'
    panel.stats.tracker=SimpleNamespace(latest={'ml':dict(value=10800,at=100),'wh':dict(value=520,at=100)})
    obj.key="last_cycle_water"
    assert W76Measurement.native_value.fget(obj)==10.8
    assert W76Measurement.extra_state_attributes.fget(obj)['basis']=='device_report'
    obj.key="last_cycle_energy"
    assert W76Measurement.native_value.fget(obj)==0.52
