"""Pure dashboard patch for 1.5.1. No HA connection or disk access."""
from copy import deepcopy

TEMP="sensor.w76g2_water_temperature"
PHASE="sensor.w76g2_wash_phase"
WATER="sensor.w76g2_last_cycle_water"
ENERGY="sensor.w76g2_last_cycle_energy"


def patch(current,raw_temp,door_hint,temp=TEMP,phase=PHASE,water=WATER,energy=ENERGY):
    """Apply to a freshly fetched copy. Never replace the entire dashboard from disk."""
    result=deepcopy(current)
    targets=[]
    for view in result.get("views",[]):
        if view.get("path")!="more":
            continue
        for section in view.get("sections",[]):
            for card in section.get("cards",[]):
                if card.get("type")!="entities":
                    continue
                rows=card.get("entities",[])
                values=[r.get("entity") if isinstance(r,dict) else r for r in rows]
                if door_hint in values:
                    targets.append((rows,values))
    if len(targets)!=1:
        raise ValueError("Expected exactly one W76G2 detail card")
    rows,values=targets[0]
    if values.count(temp)==values.count(phase)==values.count(water)==values.count(energy)==1 and raw_temp not in values:
        for key,name in ((water,"最近耗水"),(energy,"最近耗电")):
            row=rows[values.index(key)]
            if isinstance(row,dict) and row.get("name")==name+"（G1 换算）":
                row["name"]=name
        return result
    if values.count(raw_temp)!=1 or any(k in values for k in (temp,phase,water,energy)):
        raise ValueError("Unexpected detail entities")
    i=values.index(raw_temp)
    if not isinstance(rows[i],dict):
        raise ValueError("Unexpected temperature row")
    rows[i:i+1]=[dict(entity=phase,name="洗涤阶段",icon="mdi:progress-clock"),
                 dict(rows[i],entity=temp,name="水温"),
                 dict(entity=water,name="最近耗水",icon="mdi:water"),
                 dict(entity=energy,name="最近耗电",icon="mdi:lightning-bolt")]
    return result


if __name__=="__main__":
    from pathlib import Path
    import json,sys
    src=Path(sys.argv[1])/'roki-release'
    read=lambda n:json.loads((src/n).read_text('utf8'))
    ids=read("ids.json")
    current=read("lovelace.vent.final.json")
    args=ids['currentWaterTemp'],ids['door_hint']
    new=patch(current,*args)
    assert new!=current and new==patch(new,*args)
    for i,view in enumerate(current['views']):
        if view.get('path')!='more':
            assert view==new['views'][i]
    card=new['views'][2]['sections'][1]['cards'][-1]
    assert TEMP in str(card) and PHASE in str(card) and args[0] not in str(card)
    Path(__file__).with_name('more-preview.json').write_text(json.dumps(card,ensure_ascii=False,indent=2),'utf8')
    print('Local details preview and idempotence verified')
