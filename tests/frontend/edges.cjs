const fs0=require('fs')
const harness=fs0.readFileSync(__dirname+'/ui.cjs','utf8').split('const q=id=>p.locator')[0]
eval(harness+`
const state=await p.evaluate(async()=>{
 el.$('open').click();
 const a=el.h.states['sensor.w76g2_panel'].attributes;
 a.version='1.5.1'; el.draw();
 const safe=el.$('power').disabled&&el.$('refresh').disabled;
 sim({workMode:4});
 el.m=4;el.draw();el.$('book').checked=true;
 const real=Date.now;
 Date.now=()=>1798426800200;
 el.target=1798426920;el.draw();
 const minute=el.$('preview').textContent;
 Date.now=real;el.resetBooking();el.draw();
 window.usageData={total:{},monthly:{},recent:[{mode:15,end:1798426800,steps:[{time:1798426750,phase:'干燥中（推测）',progress:2,left:14,fan:0,temperature_raw:606}]}]};
 await el.showUsage();
 el.$('usageBody').querySelector('details').open=true;
 return {safe,minute,steps:el.$('usageBody').innerText,calls:calls.length};
});
console.log(state);
assert(state.safe);assert(state.minute.includes('约 1 分钟'));assert(state.steps.includes('风机未运行'));
assert(state.steps.includes('进度 2'));assert(state.steps.includes('剩余 14 分钟'));assert.equal(state.calls,0);
assert.deepEqual(errors,[]);
}finally{await browser.close()}
})()
`)
