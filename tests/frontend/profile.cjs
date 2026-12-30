const harness=require('fs').readFileSync(__dirname+'/ui.cjs','utf8').split('const q=id=>p.locator')[0];
eval(harness+`
const checks=await p.evaluate(()=>{
 el.$('open').click();sim();
 const a=el.h.states["sensor.w76g2_panel"].attributes,q=el.$;
 const changed={label:'模拟机型',order:[42],names:{42:'模拟程序'},extras:{0:'无',9:'模拟附加'},cycle:{'42/9':68},
   wash:[42],actions:['start'],levels:{set_salt:['盐','salt_level','saltFlushingLevel',2]}};
 a.catalog=changed;a.programs={42:[0,9]};a.level_limits={set_salt:2};el.draw();
 const options=Array.from(q('program').options).map(x=>x.label);
 q('program').value='42';q('program').onchange();q('extra').value='9';q('extra').onchange();
 const ready=q('model').textContent==='模拟机型'&&q('duration').textContent.includes('68')&&!q('start').disabled&&q('booking').hidden&&q('off').disabled;
 q('start').click();
 const title=q('choice').textContent;
 delete a.catalog;el.draw();
 const closed=!q('confirm').open&&q('start').disabled&&q('off').disabled&&q('refresh').disabled&&!el.trial;
 a.catalog=changed;el.draw();q('editLevels').click();
 const levels=q('material').options.length===1&&q('material').value==='set_salt'&&q('newLevel').options.length===3;
 delete a.catalog;el.draw();
 return {options,ready,title,closed,levels,locked:!q('levels').open&&q('editLevels').disabled,calls:calls.length};
});
assert.deepEqual(checks,{options:['请选择','模拟程序'],ready:true,title:'模拟程序 ＋ 模拟附加',closed:true,levels:true,locked:true,calls:0});
assert.deepEqual(errors,[]);console.log('alternate catalog, unavailable catalog, dialogs and no commands passed')
}finally{await browser.close()}
})()
`)
