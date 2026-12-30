const harness=require('fs').readFileSync(__dirname+'/ui.cjs','utf8').split('const q=id=>p.locator')[0]
eval(harness+`
const q=id=>p.locator('#'+id)
await q('open').click()
for(const width of [320,390,1000]){
 await p.setViewportSize({width,height:850})
 const state=await p.evaluate(()=>{
  const panel=()=>el.h.states['sensor.w76g2_panel'].attributes
  const draw=()=>{
   el.hass=el.h
   return ['status','detail','summary'].map(k=>el.$(k).textContent).join(' / ')
  }
  const idle={powerState:0,workMode:0,workRemainSeconds:0,workProgressState:2,fanSwitch:1,reservationRemainingTime:0};
  const active={...idle,powerState:2,workMode:1,workRemainSeconds:21,currentWaterTemp:604}
  const dry={power:2,mode:1,progress:2,phase:'烘干中',hint:'开门烘干 · 开门时间约 19:55'}
  sim(active);panel().wash=dry
  const drying=draw()
  sim(idle);panel().wash=dry
  const vent=draw(),powerOk=!el.$('power').disabled,blocked=el.$('start').disabled
  const fits=el.$('panel').scrollWidth<=el.$('panel').clientWidth+1
  panel().report={power:0,mode:0,left:0,fan:0};panel().seen=Date.now()/1000
  const off=draw()
  sim(active);panel().wash=dry
  panel().report={power:2,mode:1,left:1,progress:2,fan:0};panel().seen=Date.now()/1000
  const stopped=draw()
  const exceptions=[{doorLockState:1},{automaticDoorState:2},{alarm:1},{reservationSwitch:1},{fanSwitch:0},{workMode:1},{workRemainSeconds:2}].map(v=>{sim({...idle,...v});return draw()})
  sim(idle)
  return {vent,drying,off,stopped,exceptions,powerOk,blocked,fits}
 })
 assert(state.powerOk&&state.blocked&&state.fits)
 assert.equal(state.vent,'待机 · 风机开启 / 洗后通风（推测） / 待机 · 洗后通风（推测）')
 assert(!/开门|烘干|门位/.test(state.vent))
 assert(state.drying.includes('开门烘干 · 开门时间约 19:55（推测）')&&!state.drying.includes('洗后通风'))
 assert(!state.stopped.includes('开门烘干'))
 for(const t of [...state.exceptions,state.off])assert(!t.includes('洗后通风'))
 if(width===390)await q('panel').screenshot({path:path.join(__dirname,'ventilation.png')})
 await p.evaluate(()=>sim({reservationRemainingTime:0}))
 await q('program').selectOption('1')
 await q('extra').selectOption('3')
 assert.equal(await q('duration').textContent(),'参考时长 99 分钟')
 if(width===390)await q('panel').screenshot({path:path.join(__dirname,'lower99.png')})
 await q('extra').selectOption('0')
 assert.equal(await q('duration').textContent(),'参考时长 150 分钟')
}
assert.equal(await p.evaluate(()=>calls.length),0)
assert.deepEqual(errors,[])
console.log('ventilation, dry edge, stale fan, lower 99, standard 150, 3 widths passed')
}finally{await browser.close()}
})()
`)
