const fs0=require('fs')
const harness=fs0.readFileSync(__dirname+'/ui.cjs','utf8').split('const q=id=>p.locator')[0]
eval(harness+`
const result=await p.evaluate(async()=>{
 const obs=new MutationObserver(()=>{}),root=el.shadowRoot;
 let draws=0;const draw=el.draw.bind(el);el.draw=()=>{draws++;return draw()};
 obs.observe(root,{subtree:true,attributes:true,childList:true,characterData:true});
 for(let i=0;i<100;i++)el.hass={...el.h,states:{...el.h.states,'sensor.unrelated':{state:String(i)}}};
 const mutations=obs.takeRecords().length;
 await new Promise(r=>setTimeout(r,4200));
 const idle=draws;
 sim({powerState:0,workMode:0,workRemainSeconds:0,fanSwitch:1});
 const summary=el.$('summary').textContent;
 el.$('open').click();
 const a=el.h.states['sensor.w76g2_panel'].attributes;
 a.report={liquid_flag:1}; a.seen=Date.now()/1000-33.6;el.hass=el.h;
 const before=el.$('liquid').textContent;
 await new Promise(r=>setTimeout(r,750));
 const after=el.$('liquid').textContent;
 // 旧实体仍为相反状态时，新 report 要立即切换按钮，不能依赖手动刷新。
 const toggle=power=>{
   sim({powerState:1-power,workMode:1-power,workRemainSeconds:0});
   const panel=el.h.states['sensor.w76g2_panel'];
   panel.state='busy';panel.attributes.session='switch-'+power;el.hass=el.h;
   const blocked=el.$('off').disabled&&el.$('power').disabled;
   panel.state='idle';
   panel.attributes.report={power,mode:power,left:0,door:0,lock:0,alarm:0,reserved:0,auto:0,fan:0,delay:0};
   panel.attributes.seen=Date.now()/1000;el.hass=el.h;
   const active=id=>!el.$(id).hidden&&!el.$(id).disabled;
   return [blocked,el.$('summary').textContent,active('power'),active('off')];
 };
 return {idle,mutations,summary,before,after,on:toggle(1),off:toggle(0),calls:calls.length};
});
console.log(result);
assert.equal(result.idle,0);assert.equal(result.mutations,0);assert(result.summary.includes('风机'));
assert.equal(result.before,'缺洗碗液');assert.equal(result.after,'待开机');assert.equal(result.calls,0);
assert.deepEqual(result.on,[true,'已开机，待选择',false,true]);
assert.deepEqual(result.off,[true,'关机或待机 · 点击打开面板',true,false]);
assert.deepEqual(errors,[]);
}finally{await browser.close()}
})()
`)
