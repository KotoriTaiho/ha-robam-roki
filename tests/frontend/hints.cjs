const src=require('fs').readFileSync(__dirname+'/ui.cjs','utf8').split('const q=id=>p.locator')[0]
eval(src+`
await p.evaluate(()=>{
 el.$('open').click();
 window.renderPhase=(attrs={},patch={})=>{
  sim({powerState:2,workMode:1,workRemainSeconds:44,workProgressState:2,fanSwitch:1,
   reservationRemainingTime:0,currentWaterTemp:494,...patch});
  const a=el.h.states['sensor.w76g2_panel'].attributes;
  a.wash={power:2,mode:1,progress:2,phase:'烘干中',...attrs};el.hass=el.h;
  return [el.$('status').textContent,el.$('detail').textContent]
 }
})
for(const width of [320,390,1000]){
 await p.setViewportSize({width,height:800})
 for(const withHint of [false,true]){
  const r=await p.evaluate(b=>renderPhase(b?{hint:'开门烘干 · 开门时间约 00:27'}:{}),withHint)
  assert.equal(r[0],'烘干中')
  assert(r[1].includes('49.4 ℃')&&r[1].includes('推测')===withHint)
  assert(r[1].includes('开门烘干')===withHint)
  assert(!r[1].includes('机门'))
  assert(await p.locator('#panel').evaluate(x=>x.scrollWidth<=x.clientWidth+1))
  if(width===390)await p.locator('#panel').screenshot({path:path.join(__dirname,withHint?'hint-on.png':'hint-off.png')})
 }
}
const out=await p.evaluate(async()=>{
 const stale=[{progress:0},{mode:5},{power:3}].map(v=>renderPhase({hint:'旧提示',...v}));
 const guarded=[{alarm:1},{powerState:3},{reservationSwitch:1},{workProgressState:'unavailable'}].map(v=>renderPhase({hint:'旧提示'},v))
 const general=renderPhase({mode:2,progress:1,phase:'漂洗中'},{workMode:2,workProgressState:1});
 window.usageData={total:{},monthly:{},recent:[{mode:1,minutes:150,extra:0,end:1798477430,steps:[
  {phase:'烘干中',hint:'开门时间约 00:27',progress:2,fan:1,door:0,auto:0,left:44,time:1798475276,temperature_raw:494}]}]}
 await el.showUsage();el.$('usageBody').querySelector('details').open=true
 return {stale,guarded,general,usage:el.$('usageBody').innerText,calls:calls.length}
})
assert.equal(out.calls,0)
for(const r of [...out.stale,...out.guarded])assert(!r.join('').includes('旧提示'))
assert.equal(out.general[0],'漂洗中')
for(const v of ['进度 2','49.4 ℃','门锁 0','开门时间约 00:27（推测）','设定 150 分钟','无附加项'])assert(out.usage.includes(v),v);
assert.deepEqual(errors,[])
console.log('matched, missing, stale, guarded, history and 3 widths passed')
}finally{await browser.close()}
})()
`)
