const fs0=require('fs')
const harness=fs0.readFileSync(__dirname+'/ui.cjs','utf8').split('const q=id=>p.locator')[0]
eval(harness+`
await p.setViewportSize({width:410,height:812});
await p.evaluate(async data=>{
 el.$('open').click();window.usageData=data;
 await el.showUsage();
 el.$('usageBody').querySelector('details').open=true;
},require('./fixtures.js').legacy);
const box=p.locator('#usage');
const text=await box.innerText();
for(const v of ['10.8 L','0.52 kWh','进度 1','漂洗中（推测）'])assert(text.includes(v));
assert(await box.evaluate(x=>x.scrollWidth<=x.clientWidth+1));
await box.screenshot({path:path.join(__dirname,'usage-history-preview.png')});
assert.deepEqual(errors,[]);
console.log("old wash snapshot rendered");
}finally{await browser.close()}
})()
`)
