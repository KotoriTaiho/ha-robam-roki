const harness=require('fs').readFileSync(__dirname+'/ui.cjs','utf8').split('const q=id=>p.locator')[0]
eval(harness+`
const q=id=>p.locator('#'+id)
const rows=require('./fixtures.js').rows
await q('open').click()
await p.evaluate(()=>{
 sim({reservationRemainingTime:0})
 const a=el.h.states['sensor.w76g2_panel'].attributes
 a.cycle_minutes={'2/3':[99,103],'2/1':[87,87],'2/14':[0,100],'1/3':[55,69]}
 el.hass=el.h
})
await q('program').selectOption('2')
for(const [code,title] of [['3','本机参考时长 99–103 分钟'],['1','本机参考时长 87 分钟'],['14','以设备为准'],['0','参考时长 98 分钟']]){
 await q('extra').selectOption(code)
 assert.equal(await q('duration').textContent(),title)
}
await q('program').selectOption('1')
await q('extra').selectOption('3')
assert.equal(await q('duration').textContent(),'参考时长 99 分钟')
const show=async recent=>{
 await p.evaluate(recent=>{
  const usage={ml:50400,wh:3200,ml_count:3,wh_count:3},at=recent[0].end
  window.usageData={recent,total:usage,monthly:usage,last:{ml:{value:18000,at},wh:{value:1310,at}}}
 },recent)
 await q('usageButton').click()
 await q('usageBody').locator('article').first().waitFor()
}
const box=q('usageBody'),filter=box.locator('select')
for(const width of [320,390,1000]){
 await p.setViewportSize({width,height:875})
 await show(rows)
 const text=await box.innerText()
 for(const word of ['强力洗','下层洗','104分57秒','洗涤 46分33秒','漂洗 27分46秒','烘干 30分38秒','152分20秒','37分36秒'])assert(text.includes(word),word+text)
 assert.equal(await box.locator('.timebar').count(),3)
 assert(!(await box.locator('article').last().innerText()).includes('烘干'))
 assert(await q('usage').evaluate(x=>x.scrollWidth<=x.clientWidth+1))
 if(width===390)await q('usage').screenshot({path:path.join(__dirname,'duration.png')})
 await filter.selectOption('1')
 assert.equal(await box.locator('article').count(),2)
 assert.match(await box.innerText(),/19.80 L（2次）.*1.34 kWh（2次）/)
 await box.locator('summary').first().click()
 assert((await box.innerText()).includes('设定 99 分钟'))
 await q('usageBack').click()
}
const row=rows[0],first=row.steps[0]
const paused={...row,end:row.start+120,steps:[first,{...first,time:row.start+30,power:3},{...first,time:row.start+60}],wh:null}
await show([paused,{...row,partial:true},{...row,uncertain:true},{...row,steps:row.steps.slice(1),ml:null},{...row,steps:[first,{...first,time:first.time-1}],conflict:true}])
await filter.selectOption('1')
assert.equal(await box.locator('.timebar').count(),1)
assert((await box.innerText()).includes('暂停 30秒'))
assert((await box.innerText()).includes('洗涤 1分30秒'))
assert.match(await box.innerText(),/18.00 L（1次）.*1.31 kWh（1次）/)
assert.equal(await box.locator('.duration').count(),3)
assert.equal(await p.evaluate(()=>calls.length),0)
assert.deepEqual(errors,[])
console.log('duration, 3 simulated washes, filter, independent averages, missing and paused history, 3 widths passed')
}finally{await browser.close()}
})()
`)
