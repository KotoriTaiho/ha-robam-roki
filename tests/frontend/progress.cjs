const fs0=require('fs')
const harness=fs0.readFileSync(__dirname+'/ui.cjs','utf8').split('const q=id=>p.locator')[0]
eval(harness+`
const result=await p.evaluate(()=>{
 el.$('open').click();
 const read=(report,age=0)=>{
   sim({powerState:2,workMode:5,workRemainSeconds:14,workProgressState:2,reservationRemainingTime:0});
   const a=el.h.states['sensor.w76g2_panel'].attributes;
   a.report=report;a.seen=Date.now()/1000-age;el.hass=el.h;
   return [el.$('status').textContent,!el.$('doorInfo')];
 };
 return [read({progress:null}),read({}),read({progress:0}),read({progress:null},40),calls.length]
});
console.log(result);
assert.deepEqual(result,[['运行中',true],['烘干中',true],['运行中',true],['烘干中',true],0]);
assert.deepEqual(errors,[]);
}finally{await browser.close()}
})()
`)
