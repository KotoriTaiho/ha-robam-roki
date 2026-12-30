from dashboard import patch,WATER,ENERGY,PHASE,TEMP
def test_detail_names_are_idempotent():
    rows=['door',TEMP,PHASE,{'entity':WATER,'name':'最近耗水（G1 换算）'},{'entity':ENERGY,'name':'我的电量'}]
    view={'views':[{'path':'more','sections':[{'cards':[{'type':'entities','entities':rows}]}]}]}
    new=patch(view,'raw','door')
    assert rows[3]['name']=='最近耗水（G1 换算）'
    assert new['views'][0]['sections'][0]['cards'][0]['entities'][3:]==[dict(entity=WATER,name='最近耗水'),dict(entity=ENERGY,name='我的电量')]
    assert patch(new,'raw','door')==new
