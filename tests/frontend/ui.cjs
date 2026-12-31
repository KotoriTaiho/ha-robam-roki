const {chromium}=require('playwright'),fs=require('fs'),assert=require('assert'),path=require('path');
(async()=>{
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined,headless:true,args:['--disable-background-networking','--disable-sync','--disable-component-update']});
try{
const p=await browser.newPage({viewport:{width:390,height:790},offline:true});
p.setDefaultTimeout(2200);
const errors=[];p.on('pageerror',e=>errors.push(e.message));
await p.setContent('<style>body{font:15px "Microsoft YaHei",sans-serif;--secondary-text-color:#617177;--primary-text-color:#193039;color:#193039;background:#edf2f3}ha-card{display:block;background:#fff;border-radius:18px}</style><script>customElements.define("ha-icon",class extends HTMLElement{connectedCallback(){this.textContent=({"mdi:close":"×","mdi:power":"⏻","mdi:refresh":"↻","mdi:chevron-right":"›"})[this.getAttribute("icon")]||"◉"}})</script><w76g2-panel style="height:100px"></w76g2-panel>');
const panelScript=path.resolve(__dirname,'../../custom_components/robam_roki/w76g2-panel.js');
await p.addScriptTag({path:panelScript});
const nextTarget=Function(fs.readFileSync(panelScript,'utf8').match(/function nextTarget[^]*?\n\}/)[0]+';return nextTarget')();
const nearMidnight=Date.parse('2026-12-31T23:45:15+08:00')/1000;
assert.equal(nextTarget('00:15',nearMidnight),Date.parse('2027-01-01T00:15:00+08:00')/1000);
assert.equal(nextTarget('23:50',nearMidnight),nearMidnight+285);
assert.equal(nextTarget('23:45',nearMidnight),nearMidnight+86400-15);
assert.equal(nextTarget('',nearMidnight),null);
assert.equal(nextTarget('24:00',nearMidnight),null);
await p.evaluate(data=>window.backend=data,JSON.parse(fs.readFileSync(path.join(__dirname,'../../panel-config.json'),'utf8')));
await p.evaluate(card=>{
window.el=document.querySelector('w76g2-panel');window.calls=[];
 el.setConfig({entities:Object.fromEntries(Object.keys(JSON.parse(card)).map(k=>[k,k]))});
window.sim=(over={})=>{
 const values={powerState:1,workMode:1,doorLockState:0,childLockState:0,alarm:0,reservationSwitch:0,automaticDoorState:0,fanSwitch:0,lackRinseState:1,lackSaltState:0,dishwashingLiquidState:0,saltFlushingLevel:3,rinseAgentLevel:4,automaticReleaseSwitch:4,...over};
 const states=Object.fromEntries(Object.entries(values).map(([k,v])=>[k,{state:String(v)}]));
 states["sensor.w76g2_panel"]={state:'idle',attributes:{session:'fake',...structuredClone(backend)}};
 const {workMode:mode,workProgressState:progress,powerState:power}=values;
 if(power===2&&[1,2,3,4,5,6,15,26].includes(mode))
   states["sensor.w76g2_panel"].attributes.wash={power,mode,progress,phase:mode===4&&progress===2?'运行中':mode===5&&progress===1?'洗涤或漂洗':['洗涤中','漂洗中','烘干中'][progress]};
 el.hass={connected:true,states,callWS:async x=>x.service==='w76g2_history'&&x.return_response?{response:{records:window.rows||[],usage:window.usageData}}:calls.push(x.service_data)};
 };sim({powerState:0,workMode:0,workRemainSeconds:0})},JSON.stringify(JSON.parse(fs.readFileSync(path.join(__dirname,'../../card.example.json'),'utf8')).entities));
const q=id=>p.locator('#'+id),count=()=>p.evaluate(()=>calls.length);
await q('open').click();assert(await q('program').isDisabled());await p.evaluate(()=>sim({powerState:0,workMode:0,workRemainSeconds:0,fanSwitch:1,doorLockState:1}));assert(await q('power').isDisabled());
await p.evaluate(()=>sim({powerState:0,workMode:1,workRemainSeconds:0,fanSwitch:1}));assert(await q('power').isDisabled());
await p.evaluate(()=>sim({powerState:0,workMode:0,workRemainSeconds:0,fanSwitch:1}));assert(await q('power').isEnabled());
await q('power').click();assert.equal(await count(),1);
assert(await q('off').isHidden());
await p.evaluate(()=>sim());assert(await q('start').isDisabled());
for(const [k,n] of [[1,5],[3,5],[26,5],[6,3],[5,2],[29,1],[27,1],[25,1],[4,2]]){
 await q('program').selectOption(String(k));assert.equal(await p.locator('#extra option').count(),n);
 assert.equal(await q('extra').inputValue(),'0');if(n>1)await q('extra').selectOption('14')
}
assert.equal(await count(),1);
for (const width of [320,390,1100]){
 await p.setViewportSize({width,height:width>400?820:690});
 assert(await q('panel').evaluate(x=>x.scrollWidth<=x.clientWidth+1));
 if(width==390)await q('panel').screenshot({path:path.join(__dirname,'mobile.png')})
}
await p.evaluate(()=>sim({fanSwitch:1}));assert(await q('start').isDisabled());await p.evaluate(()=>sim());await q('start').click();assert(await q('confirm').isVisible());await q('no').click();assert.equal(await count(),1);
await q('start').click();await p.evaluate(()=>sim({doorLockState:1}));assert(!await q('confirm').isVisible());assert(await q('start').isDisabled());
await p.evaluate(()=>sim());await q('start').click();await q('yes').click();assert.equal(await count(),2);
assert.deepEqual(await p.evaluate(()=>calls[1]),{operation:'start',mode:4,extra:14,confirmed:true,session:'fake'});
await p.setViewportSize({width:390,height:720});
await p.evaluate(()=>sim({powerState:2,workMode:25,workRemainSeconds:9,automaticDoorState:2,fanSwitch:1,rinseAgentLevel:2}));assert(await q('start').isDisabled());assert(await q('program').isDisabled());
assert((await q('dose').textContent()).includes('4 档'));assert((await q('rlevel').textContent()).includes('2 档'));
await q('panel').screenshot({path:path.join(__dirname,'running.png')});
assert(await q('off').isHidden());
assert(await q('pause').isHidden());assert(await q('pause').isDisabled());
assert(await q('stop').isVisible());assert(await q('stop').evaluate(b=>b.offsetWidth===b.parentElement.clientWidth));
await q('pause').evaluate(b=>b.click());assert.equal(await count(),2);
await p.evaluate(()=>sim({powerState:2,workMode:2,workRemainSeconds:98}));
assert(await q('pause').isVisible());assert(await q('pause').isEnabled());
await q('pause').click();assert.equal(await p.evaluate(()=>calls[2].operation),'pause');
await p.evaluate(()=>sim({powerState:3,doorLockState:1}));assert(await q('pause').isDisabled());
await p.evaluate(()=>sim({powerState:3,workMode:25,automaticDoorState:2}));
assert(await q('off').isHidden());
await q('pause').click();assert.equal(await p.evaluate(()=>calls[3].operation),'resume');
await q('stop').click();assert.equal(await count(),4);
await q('stop').hover();await p.mouse.down();await p.evaluate(()=>sim({powerState:2,workMode:4}));await p.waitForTimeout(1650);await p.mouse.up();assert.equal(await count(),4);
await q('stop').hover();await p.mouse.down();await p.waitForTimeout(1650);await p.mouse.up();assert.equal(await count(),5);
assert.deepEqual(await p.evaluate(()=>calls[4]),{operation:'stop',expected:2,mode:4,held:true,session:'fake'});
await p.evaluate(()=>sim({powerState:0,workMode:0,workRemainSeconds:0}));assert(!await q('ops').isVisible());
await q('logs').click();assert((await q('list').innerText()).includes('暂无新记录'));await q('back').click();
await p.evaluate(()=>window.rows=Array.from({length:50},(_,i)=>({time:1797000000-i*100,operation:'start',mode:4,extra:14,ack:'ok',result:i?'matched':'mismatch',phase:'done',before:{power:1},after:{power:2,mode:4,minutes:i?58:35,extra:i?14:0}})));
await q('logs').click();assert.equal(await p.locator('article').count(),50);
assert((await p.locator('article').first().innerText()).includes('回读不符'));
assert((await p.locator('article').first().innerText()).includes('快速洗 ＋ UV 储存'));
assert((await p.locator('article').first().innerText()).includes('快速洗 · 无'));
for(const width of [320,390,1100]){
 await p.setViewportSize({width,height:720});
 assert(await q('history').evaluate(x=>x.scrollWidth<=x.clientWidth+1));
 if(width===390)await p.screenshot({path:path.join(__dirname,'history.png')})
}
await q('back').click();assert.equal(await count(),5);
await p.setViewportSize({width:320,height:690});
for(const field of ['alarm','reservationSwitch','childLockState','automaticDoorState']){
 await p.evaluate(k=>sim({[k]:1}),field);assert(await q('off').isDisabled());
}
await p.evaluate(()=>sim({workRemainSeconds:9000,fanSwitch:1}));
assert(await q('off').isEnabled());assert(await q('power').isHidden());
assert(await q('panel').evaluate(x=>x.scrollWidth<=x.clientWidth+1));
await p.evaluate(()=>sim({workRemainSeconds:9000}));
await q('program').selectOption('4');await q('extra').selectOption('14');
await q('off').click();
assert.equal(await count(),6);assert(!await q('confirm').isVisible());
assert.deepEqual(await p.evaluate(()=>calls[5]),{operation:'power_off',session:'fake'});
await p.evaluate(()=>sim({powerState:0,workMode:0,workRemainSeconds:0}));
assert(await q('off').isHidden());assert(await q('power').isEnabled());
assert.equal(await q('program').inputValue(),'0');
await p.evaluate(()=>window.rows=[{time:1797000000,operation:'power_off',ack:'ok',result:'matched',phase:'done',before:{power:1},after:{power:0}}]);
await q('logs').click();assert((await q('list').innerText()).includes('关机'));
await q('back').click();
await p.evaluate(()=>sim({powerState:0,workMode:0,workRemainSeconds:0,dishwashingLiquidState:1}));
assert.equal(await q('liquid').innerText(),'缺洗碗液');assert((await q('summary').textContent()).includes('缺洗碗液'));
await p.evaluate(()=>sim({dishwashingLiquidState:0}));
assert.equal(await q('liquid').innerText(),'未报警');
await p.evaluate(()=>{
 window.sample=(more=[])=>{
   sim({lackRinseState:0,dishwashingLiquidState:0});
   const h=el.h,a=h.states['sensor.w76g2_panel'].attributes;
   a.seen=Date.now()/1000;a.report={liquid_flag:1};el.hass=h;
 };sample();
});
assert.equal(await q('liquid').innerText(),'缺洗碗液');
assert((await q('dose').innerText()).includes('4 档'));assert.equal(await q('rinse').innerText(),'未报警');
const clean=async(id='panel')=>assert(!/核验|已核实|待核实|已实测|已适配|仅有 App|已有记录|已核对|核实编码|暂无直接记录|回读相符|程序码|附加码|暂停曾超时/.test(await q(id).innerText()));
const inspect=async(m,x)=>{
 await q('program').selectOption(String(m));
 if(x)await q('extra').selectOption(String(x));
 await clean();
  assert.equal(await q('extra').inputValue(),String(x))
};
await inspect(3,13);
await q('start').click();await clean('confirm');assert((await q('caution').textContent()).includes('缺洗碗液'));await q('no').click();
for(const width of [320,390,1100]){
 await p.setViewportSize({width,height:780});assert(await q('panel').evaluate(x=>x.scrollWidth<=x.clientWidth+1));
 if(width===390)await q('panel').screenshot({path:path.join(__dirname,'sample.png')})
}
let combinations=0;
for(const [mode,opts] of Object.entries({1:[0,1,14,13,3],2:[0,1,14,13,3],15:[0],3:[0,1,14,13,3],4:[0,14],5:[0,14],6:[0,14,3],25:[0],26:[0,1,14,13,3],27:[0],29:[0]})){
 for(const x of opts){
  await inspect(Number(mode),x);combinations++;
 }
}
assert.equal(combinations,31);
await p.evaluate(()=>sim({dishwashingLiquidState:'unavailable'}));assert.equal(await q('liquid').innerText(),'未知');
await p.evaluate(()=>sim({dishwashingLiquidState:7}));assert.equal(await q('liquid').innerText(),'未知');
await p.evaluate(()=>sim({powerState:0,workMode:0,workRemainSeconds:0,dishwashingLiquidState:0}));assert.equal(await q('liquid').innerText(),'待开机');
await p.evaluate(()=>sample());
await p.evaluate(()=>{const h=el.h;h.states['sensor.w76g2_panel'].attributes.seen-=90;el.hass=h});
assert.equal(await q('liquid').innerText(),'未报警');
assert.equal(await count(),6);
await p.evaluate(()=>sim());
await inspect(2,0);assert.equal(await p.locator('#extra option').count(),5);
assert((await q('duration').textContent()).includes('98'));
await inspect(15,0);assert(await q('extra').isDisabled());assert((await q('duration').textContent()).includes('84'));
assert(await q('book').isVisible());assert(await q('when').isHidden());
await q('book').check();assert(await q('when').isVisible());assert(await q('start').isDisabled());
await q('when').fill('08:10');await q('book').uncheck();assert(await q('when').isHidden());assert.equal(await q('when').inputValue(),'');assert(await q('start').isEnabled());
await inspect(25,0);assert(await q('booking').isHidden());
await inspect(4,14);await q('book').check();
const time=await p.evaluate(()=>new Date(Date.now()+9*3600000).toISOString().slice(11,16));
await q('when').fill(time);
const goal=await p.evaluate(()=>el.target);assert(goal*1000>Date.now() && goal*1000-Date.now()<=3600005);
for(const width of [320,390,1100]){
 await p.setViewportSize({width,height:770});assert(await q('panel').evaluate(x=>x.scrollWidth<=x.clientWidth+1));
 if(width===390)await q('panel').screenshot({path:path.join(__dirname,'schedule.png')})
}
await q('start').click();await clean('confirm');assert((await q('caution').textContent()).includes('立即启动'));
await q('no').click();assert.equal(await count(),6);
await q('start').click();await p.evaluate(()=>{el.target-=86400;el.draw()});
assert(!await q('confirm').isVisible());assert(await q('start').isDisabled());
await q('when').fill('');await q('when').fill(time);
await q('start').click();await q('yes').click();
assert.deepEqual(await p.evaluate(()=>calls[6]),{operation:'schedule',mode:4,extra:14,confirmed:true,session:'fake',target:goal});
await p.evaluate(()=>sim({powerState:2,workMode:4,reservationSwitch:1,reservationRemainingTime:58}));
assert.equal(await q('status').innerText(),'预约中');assert((await q('detail').innerText()).includes('58'));
assert(await q('ops').isHidden());assert(await q('start').isHidden());assert(await q('booking').isHidden());
await p.evaluate(()=>sim({powerState:1,workMode:4,reservationSwitch:1}));assert(await q('off').isHidden());
await p.evaluate(()=>sim());await inspect(2,0);assert(!await q('book').isChecked());assert(await q('when').isHidden());
await q('book').check();await q('when').fill(time);await inspect(3,0);assert(await q('when').isHidden());assert.equal(await q('when').inputValue(),'');
await q('book').check();await q('when').fill(time);await q('close').click();await q('open').click();await inspect(3,0);assert(await q('when').isHidden());assert.equal(await count(),7);
await p.evaluate(()=>{
 window.waiting=(x={})=>sim({powerState:2,workMode:2,reservationSwitch:1,reservationSettingTime:60,reservationRemainingTime:58,additionalFunction:'[0]',...x});
 waiting()
});
assert(await q('manage').isVisible());assert(await q('ops').isHidden());
for(const width of [320,390,1100]){
 await p.setViewportSize({width,height:760});assert(await q('panel').evaluate(x=>x.scrollWidth<=x.clientWidth+1));
 if(width===390)await q('panel').screenshot({path:path.join(__dirname,'booking-actions.png')});
}
await q('start_now').click();assert((await q('choice').textContent()).includes('日常洗'));
await q('no').click();assert.equal(await count(),7);
await q('cancel_schedule').click();await p.evaluate(()=>sim({powerState:2,workMode:2}));
assert(await q('confirm').isHidden());assert(await q('manage').isHidden());assert(await q('ops').isVisible());
await p.evaluate(()=>waiting());await q('start_now').click();await p.evaluate(()=>waiting({additionalFunction:'[14]'}));
assert(await q('confirm').isHidden());assert.equal(await count(),7);
for(const key of ['doorLockState','fanSwitch','automaticDoorState']){
 await p.evaluate(k=>waiting({[k]:1}),key);assert(await q('start_now').isDisabled());assert(await q('cancel_schedule').isEnabled())
}
for(const vals of [{alarm:1},{childLockState:1},{reservationRemainingTime:1},{additionalFunction:'unavailable'},{reservationSettingTime:11}]){
 await p.evaluate(v=>waiting(v),vals);assert(await q('start_now').isDisabled());assert(await q('cancel_schedule').isDisabled())
}
await p.evaluate(()=>waiting({powerState:0,workMode:0,workRemainSeconds:0}));
assert(await q('manage').isHidden());assert(await q('power').isEnabled());assert((await q('status').innerText()).includes('关机'));
for(const op of ['start_now','cancel_schedule']){
 await p.evaluate(()=>waiting({workMode:3,additionalFunction:'[14]'}));
 await q(op).click();assert((await q('choice').textContent()).includes('节能洗 ＋ UV 储存'));
 assert((await q('caution').textContent()).includes(op==='start_now'?'立即运行':'关机'));
 await q('yes').click();
 assert.deepEqual(await p.evaluate(()=>calls.at(-1)),{operation:op,extra:14,mode:3,delay:58,scheduled:60,session:'fake',confirmed:true});
}
assert.equal(await count(),9);
await p.evaluate(()=>{window.ops=['pause','stop','start_now'];sim({powerState:2,workMode:15})});
await clean();
await p.evaluate(()=>sim({powerState:3,workMode:1}));
await clean();
await p.evaluate(()=>waiting({workMode:3,additionalFunction:'[14]'}));
await clean();
await p.evaluate(()=>sim());await inspect(1,14);
await clean();
await q('logs').click();assert.equal(await q('audit').count(),0);await q('back').click();
await clean();
await clean();
await clean();
await p.evaluate(()=>sim({powerState:3,workMode:2}));
await clean();
await p.evaluate(()=>sim({powerState:2,workMode:25}));
await clean();
await p.evaluate(()=>waiting({workMode:15}));
await clean();
assert.equal(await count(),9);
await p.evaluate(()=>window.rows=calls.slice(-2).map(v=>({...v,time:1797000000,ack:'ok',result:'matched',phase:'done'})));
await q('logs').click();
assert.equal(await q('audit').count(),0);
for(const op of ['结束预约','立即工作'])assert((await q('list').innerText()).includes(op+' · 节能洗 ＋ UV 储存'));
for(const width of [320,390,1100]){
 await p.setViewportSize({width,height:720});assert(await q('history').evaluate(x=>x.scrollWidth<=x.clientWidth+1));
 if(width===390){await q('history').evaluate(x=>x.scrollTop=0);await q('history').screenshot({path:path.join(__dirname,'action-summary.png')})}
}
await q('back').click();
await p.evaluate(()=>sim({powerState:2,workMode:25,workRemainSeconds:9,automaticDoorState:2,fanSwitch:1}));
await clean();assert(await q('pause').isHidden());assert(await q('stop').isEnabled());
await q('stop').hover();await p.mouse.down();await p.waitForTimeout(1700);await p.mouse.up();
assert.deepEqual(await p.evaluate(()=>calls[9]),{operation:'stop',expected:2,mode:25,held:true,session:'fake'});
assert.equal(await count(),10);
await p.evaluate(()=>{window.standby=(v={})=>sim({powerState:0,workMode:0,workRemainSeconds:0,reservationRemainingTime:0,automaticReleaseSwitch:3,...v});standby()});
await p.setViewportSize({width:390,height:760});
await q('editLevels').click();assert(await q('levels').isVisible());
assert(await q('saveLevel').isDisabled());assert.equal(await q('newLevel').inputValue(),'4');
assert.equal(await p.locator('#newLevel option').count(),7);
assert.equal(await p.locator('#material option').count(),3);
await q('newLevel').selectOption('0');assert(await q('saveLevel').isEnabled());
await q('material').selectOption('set_salt');
assert.equal(await p.locator('#newLevel option').count(),9);
assert.equal(await q('newLevel').inputValue(),'3');
assert(await q('saveLevel').isDisabled());
await q('newLevel').selectOption('8');
assert((await q('levelText').innerText()).includes('3 档调整为 8 档'));
assert((await q('doseInfo').innerText()).includes('投放 3 档'));
await q('dropLevel').click();assert.equal(await count(),10);
for(const v of [{fanSwitch:1},{doorLockState:1},{automaticDoorState:1},{powerState:2,workMode:2},{powerState:1},{alarm:1},{reservationSwitch:1},{reservationRemainingTime:3},{automaticReleaseSwitch:'unknown'},{automaticReleaseSwitch:9},{saltFlushingLevel:'unknown'},{childLockState:1}]){
 await p.evaluate(()=>standby());await q('editLevels').click();await q('newLevel').selectOption('3');await p.evaluate(x=>standby(x),v);
 assert(await q('saveLevel').isDisabled());await q('closeLevels').click()
}
await p.evaluate(()=>standby());await q('editLevels').click();await q('newLevel').selectOption('3');
await p.evaluate(()=>standby({rinseAgentLevel:5}));assert(await q('saveLevel').isDisabled());
await q('dropLevel').click();assert.equal(await count(),10);
for(const [operation,level,expected] of [['set_rinse',3,4],['set_salt',4,3],['set_detergent',4,3]]){
 await p.evaluate(()=>standby());
 await q('editLevels').click();await q('material').selectOption(operation);await q('newLevel').selectOption(String(level));
 for(const width of [320,390,1100]){
  await p.setViewportSize({width,height:740});assert(await q('levels').evaluate(x=>x.scrollWidth<=x.clientWidth+1));
  if(operation==='set_detergent'){assert.equal(await p.locator('#newLevel option').count(),9);assert((await q('doseInfo').innerText()).includes('0–8 档'))}
  if(width===390&&operation==='set_detergent')await q('levels').screenshot({path:path.join(__dirname,'levels.png')})
 }
 await q('saveLevel').click();
 assert.deepEqual(await p.evaluate(()=>calls.at(-1)),{operation,level,expected,session:'fake',confirmed:true})
}
assert.equal(await count(),13);
await p.evaluate(()=>window.rows=calls.slice(-3).map(v=>({...v,time:1797000000,ack:'ok',result:'matched',phase:'done',before:{power:0,detergent_level:3,rinse_level:4,salt_level:3},after:{power:0,detergent_level:v.operation==='set_detergent'?4:3,rinse_level:v.operation==='set_rinse'?3:4,salt_level:v.operation==='set_salt'?4:3}})));
await q('logs').click();const items=await q('list').innerText();
assert(items.includes('洗涤剂调档 · 3 → 4 档')&&items.includes('洗涤剂 4 档')&&items.includes('光亮剂调档 · 4 → 3 档')&&items.includes('洗碗盐调档 · 3 → 4 档')&&items.includes('光亮剂 4 档 · 洗碗盐 4 档'));
assert.equal(await q('audit').count(),0);
await q('back').click();
await p.evaluate(()=>{window.dry=(v={})=>sim({powerState:2,workMode:5,workProgressState:2,fanSwitch:1,workRemainSeconds:14,
 reservationRemainingTime:0,automaticVentilationSwitch:0,currentWaterTemp:466,automaticReleaseSwitch:3,lackRinseState:0,...v});dry()});
assert.equal(await q('status').innerText(),'烘干中');
assert.equal(await q('doorInfo').count(),0);
assert((await q('detail').innerText()).includes('46.6 ℃'));
assert((await q('summary').textContent()).includes('烘干中 · 智能洗'));
for(const width of [320,390,1100]){
 await p.setViewportSize({width,height:750});
 assert(await q('panel').evaluate(x=>x.scrollWidth<=x.clientWidth+1));
 if(width===390)await q('panel').screenshot({path:path.join(__dirname,'drying.png')})
}
for(const v of [{powerState:0,workMode:0,workRemainSeconds:0},{powerState:3},{powerState:1},{workMode:4},{workMode:25},{workMode:27},{workMode:29},{workRemainSeconds:0},{workProgressState:1},{reservationSwitch:1},{reservationRemainingTime:12},{alarm:1}]){
 await p.evaluate(v=>dry(v),v);assert.equal(await q('doorInfo').count(),0);assert(!(await q('summary').textContent()).includes('烘干中'))
}
for(const v of [{fanSwitch:0},{doorLockState:1},{automaticDoorState:1},{automaticDoorState:2},{automaticDoorState:3}]){
 await p.evaluate(v=>dry(v),v);assert(!(await q('detail').innerText()).includes('门'))
}
await p.evaluate(()=>dry({fanSwitch:0,workRemainSeconds:1,currentWaterTemp:427}));
assert((await q('detail').innerText()).includes('42.7 ℃'));
assert.equal(await q('status').innerText(),'烘干中');
for(const n of [0,3,4,5,6,8,9]){
 await p.evaluate(n=>dry({automaticReleaseSwitch:n}),n);
 assert.equal(await q('dose').innerText(),n>8?'档位未知':'投放 '+n+' 档')
}
await p.evaluate(()=>{dry();const h=el.h,a=h.states['sensor.w76g2_panel'].attributes;a.report={progress:2,temperature_raw:557,detergent_level:5,left:36};a.seen=Date.now()/1000;el.hass=h});
assert((await q('detail').innerText()).includes('55.7 ℃'));
assert.equal(await q('dose').innerText(),'投放 5 档');
await p.evaluate(()=>{const h=el.h;h.states['sensor.w76g2_panel'].attributes.seen-=40;el.hass=h});
assert.equal(await q('dose').innerText(),'投放 3 档');
assert.equal(await count(),13);
await p.evaluate(()=>dry({workProgressState:1,fanSwitch:0,workMode:1,currentWaterTemp:557}));
assert.equal(await q('status').innerText(),'漂洗中');
assert((await q('detail').innerText()).includes('55.7 ℃'));
await p.evaluate(()=>{dry({workProgressState:0,fanSwitch:0,workMode:1,currentWaterTemp:557,workRemainSeconds:130});
 const h=el.h;h.states['sensor.w76g2_panel'].attributes.wash={mode:1,power:2,progress:0,phase:'洗涤中',hint:'主洗'};el.hass=h});
assert.equal(await q('status').innerText(),'洗涤中');assert((await q('detail').innerText()).includes('主洗（推测）'));
await p.setViewportSize({width:390,height:800});
await q('panel').screenshot({path:path.join(__dirname,'wash.png')});
await p.evaluate(()=>dry({workMode:4,workProgressState:1,currentWaterTemp:'unavailable'}));
assert((await q('detail').innerText()).includes('水温 未知'));
assert.equal(await q('status').innerText(),'漂洗中');
await p.evaluate(()=>dry({workMode:15,workProgressState:2}));
assert.equal(await q('status').innerText(),'烘干中');
await p.evaluate(()=>{window.usageData={total:{},monthly:{},month:'2026-12',recent:[],events:[]}});
await q('usageButton').click();
assert((await q('usageBody').innerText()).includes('下次正常洗涤'));
await q('usageBack').click();
await p.evaluate(data=>{window.usageData=data},require('./fixtures.js').incomplete);
await q('usageButton').click();
await p.locator('#usage article summary').first().click();
assert((await q('usageBody').innerText()).includes('暂无数据'));
assert(!(await q('usageBody').innerText()).includes('0 kWh'));
assert((await q('usageBody').innerText()).includes('65.2 ℃'));
for(const width of [320,390,1100]){
 await p.setViewportSize({width,height:860});
 assert(await q('usage').evaluate(x=>x.scrollWidth<=x.clientWidth+1));
 if(width===390)await q('usage').screenshot({path:path.join(__dirname,'stats.png')});
}
await q('usageBack').click();
await p.evaluate(()=>{window.usageData={month:'2026-12',monthly:{ml:11000,ml_count:1},total:{ml:11000},events:[{code:12,length:4,at:1797000000,values:[11,0,9]}],recent:[{mode:1,end:1797000000,ml:11000,steps:[]}]}});
await q('usageButton').click();
assert((await q('usageBody').innerText()).includes('11 L'));
assert((await q('usageBody').innerText()).includes('暂无数据'));
await q('usageBack').click();assert.equal(await count(),13);
await p.evaluate(()=>{
 const at=1797000000,values={ml:10800,wh:520,ml_count:1,wh_count:1};
 window.usageData={month:'2026-12',monthly:values,total:values,recent:[{mode:1,end:at,steps:[],...values}],
 last:{ml:{value:10800,at},wh:{value:520,at}}};
});
await q('usageButton').click();
const ref=await q('usageBody').innerText();
for(const v of ['10.8 L','0.52 kWh','累计'])assert(ref.includes(v));
assert(!/G1|待核对|采集诊断/.test(ref));
for(const width of [320,390,1100]){
 await p.setViewportSize({width,height:810});
 assert(await q('usage').evaluate(x=>x.scrollWidth<=x.clientWidth+1));
 if(width===390){
  await p.evaluate(()=>{const r=el.shadowRoot.querySelector('#usage header strong');r.textContent='洗涤统计 · 模拟数据'});
  await q('usage').screenshot({path:path.join(__dirname,'usage-preview.png')});
 }
}
await q('usageBack').click();assert.equal(await count(),13);
assert.deepEqual(errors,[]);console.log('UI simulation passed')
}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
