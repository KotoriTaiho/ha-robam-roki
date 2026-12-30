const harness=require("fs").readFileSync(__dirname+"/ui.cjs","utf8").split("const q=id=>p.locator")[0];
eval(harness+`
const result=await p.evaluate(async()=>{
 el.$('open').click();
 const q=el.$, standby=()=>sim({powerState:0,workMode:0,workRemainSeconds:0,automaticReleaseSwitch:4});
 const state=()=>el.h.states["sensor.w76g2_panel"].attributes;
 standby();
 q('editLevels').click();q('material').value='set_detergent';q('material').onchange();
 const a=state();
 delete a.level_limits.set_detergent;el.draw();
 const closed=!q('levels').open&&!el.edit;
 const dose=q('dose').textContent;
 const picks=Array.from(q('material').options,x=>x.value);
 await el.action({operation:'set_detergent',level:3,expected:4,confirmed:true,session:a.session});
 a.report={detergent_level:null};a.seen=Date.now()/1000;el.draw();
 const missing=q('dose').textContent;
 a.report.detergent_level=9;el.draw();
 const overflow=q('dose').textContent;
 a.report.detergent_level=4;a.level_limits={};el.draw();
 const readOnly=q('editLevels').hidden&&q('dose').textContent===dose;
 delete a.catalog.levels.set_salt;delete a.catalog.levels.set_rinse;el.draw();
 const single=q('salt').parentElement.hidden&&q('rinse').parentElement.hidden&&!q('liquid').parentElement.hidden;
 a.catalog.levels={};el.draw();
 const empty=getComputedStyle(q('supplies')).display==='none';
 for(const mutate of [x=>delete x.catalog,x=>delete x.catalog.actions,x=>delete x.catalog.levels,x=>x.version="1.7.0",
                      x=>x.catalog.levels.set_salt=null,x=>x.level_limits.set_salt=99]){
   standby();mutate(state());el.draw();
   q('refresh').click();await q('refresh').onclick();await el.action({operation:'read'});await el.action({operation:'power'});
   if(!q('refresh').disabled||!q('power').disabled)throw Error("incomplete catalog");
 }
 const guarded=calls.length;
 standby();await q('refresh').onclick();
 return {closed,dose,picks,missing,overflow,readOnly,single,empty,guarded,calls};
});
assert.deepEqual(result,{closed:true,dose:'投放 4 档',picks:['set_rinse','set_salt'],missing:'档位未知',overflow:'档位未知',readOnly:true,single:true,empty:true,guarded:0,calls:[{operation:'read'}]});
assert.deepEqual(errors,[]);console.log('read-only, unavailable and invalid readings, menu changes, guard and refresh passed')
}finally{await browser.close()}
})()
`)
