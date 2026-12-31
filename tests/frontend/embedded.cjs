// A fresh HA installation: picker, editor and auto binding without custom resource or entity mapping.
const {chromium}=require('playwright'),fs=require('fs'),assert=require('assert'),path=require('path');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined,headless:true});
 try{
  const p=await browser.newPage({offline:true});
  p.setDefaultTimeout(3000);
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  await p.setContent('<!doctype html><style>body{margin:0;padding:16px;background:#f0f4f6;font:15px "Microsoft YaHei",sans-serif;--primary-text-color:#163640;--secondary-text-color:#536973;--primary-color:#047970}w76g2-panel{max-width:480px;display:block;margin:auto}h3{font-size:14px;color:#46616c;margin:16px auto 8px;max-width:480px}</style><script>customElements.define("ha-card",class extends HTMLElement{connectedCallback(){this.style.cssText="background:white;border-radius:16px;box-shadow:0 1px 3px #1232"}});customElements.define("ha-icon",class extends HTMLElement{connectedCallback(){this.innerHTML=this.getAttribute("icon")==="mdi:dishwasher"?\'<svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="4" y="2" width="16" height="20" rx="2"/><path d="M4 8h16M7 5h4M15 5h2M7 12a5 5 0 0 0 10 0"/></svg>\':"›"}})</script>');
  const js=path.resolve(__dirname,'../../custom_components/robam_roki/w76g2-panel.js');
  await p.addScriptTag({path:js});
  await p.addScriptTag({path:js});
  await p.evaluate(config=>{
   window.calls=[];
   const Card=customElements.get('w76g2-panel');
   if(customElements.get('robam-w76g2-page')||window.customCards.length!==1)throw Error('unexpected registration');
   const suggest=window.customCards[0].getEntitySuggestion;
   if(suggest({},'sensor.other')!==null||suggest({},'sensor.w76g2_panel').map(x=>x.config.layout).join()!=='standard,compact,detail')throw Error('wrong suggestions');
   window.page=document.createElement(window.customCards[0].type);
   page.setConfig(Card.getStubConfig());
   document.body.append(page);
   window.update=(readings,attrs={})=>{
    const panel={state:'idle',attributes:{...config,session:'offline',readings,...attrs}};
    page.hass={connected:true,states:{'sensor.w76g2_panel':panel},callWS:async req=>calls.push(req)};
   };
   window.ready={powerState:1,workMode:0,workRemainSeconds:0,doorLockState:0,childLockState:0,
    alarm:0,reservationSwitch:0,reservationRemainingTime:0,automaticDoorState:0,fanSwitch:0,
    lackRinseState:0,lackSaltState:0,dishwashingLiquidState:0,rinseAgentLevel:4,
    saltFlushingLevel:3,automaticReleaseSwitch:4};
   update(ready);
  },JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../panel-config.json'),'utf8')));
  const q=id=>p.locator('#'+id);
  const edited=await p.evaluate(()=>{
   const editor=page.constructor.getConfigElement(),old={type:'custom:w76g2-panel',entities:{powerState:'sensor.power'},grid_options:{columns:9}};
   document.body.append(editor);editor.setConfig(old);
   let result;
   editor.addEventListener('config-changed',e=>result=e.detail.config);
   editor.shadowRoot.querySelector('[value=detail]').click();
   editor.remove();page.preview=true; page.$('open').click();page.preview=false;
   return [result,old.layout===undefined,page.$('panel').open,page.getCardSize()]
  });
  assert.deepStrictEqual(edited,[{type:'custom:w76g2-panel',entities:{powerState:'sensor.power'},grid_options:{columns:9},layout:'detail'},true,false,2]);
  await q('open').click();
  assert(await q('panel').isVisible() && await q('more').isHidden());
  assert((await q('status').innerText()).includes('已开机'));

  await q('program').selectOption('4');
  for(const width of [320,390,1100]){
   await p.setViewportSize({width,height:820});
   assert(await q('panel').evaluate(e=>e.scrollWidth<=e.clientWidth+1 && e.getBoundingClientRect().right<=innerWidth));

  }
  await q('start').click();
  assert(await q('confirm').isVisible());
  await q('no').click();
  await p.evaluate(()=>update({...ready,powerState:2,workMode:4,workProgressState:1,workRemainSeconds:8,currentWaterTemp:401},
    {wash:{power:2,mode:4,progress:1,phase:'漂洗中'}}));
  assert.equal(await q('status').innerText(),'漂洗中');
  assert((await q('detail').innerText()).includes('40.1 ℃'));
  await p.evaluate(()=>update({}));
  assert.equal(await q('status').innerText(),'暂不可用');
  assert(await q('start').isDisabled());
  await p.evaluate(()=>{page.remove();document.body.append(page);update(ready)});
  await p.evaluate(()=>page.$('panel').close());
  await p.evaluate(()=>{
   window.cards=[];
   const cfg=page.h.states['sensor.w76g2_panel'].attributes;
   page.remove();
   for(const [layout,name] of [['compact','紧凑'],['standard','标准'],['detail','详情']]){
    const card=document.createElement('w76g2-panel');
    card.setConfig({layout});
    // HA sections view assigns its own layout after card setup.
    card.layout='grid';
    const rows=card.getGridOptions().rows;
    card.setConfig({layout});
    if(card.layout!=='grid')throw Error('Card must preserve HA layout');
    card.style.height=(rows*64-8)+'px';
    const h=document.createElement('h3');h.textContent=name;
    document.body.append(h,card);cards.push(card);
    card.hass={...page.h,states:{'sensor.w76g2_panel':{state:'idle',attributes:{...cfg,readings:{...ready,powerState:2,workMode:4,workProgressState:1,workRemainSeconds:18,currentWaterTemp:401},wash:{power:2,mode:4,progress:1,phase:'漂洗中'}}}}};
   }
  });
  for(const width of [320,390,1100]){
   await p.setViewportSize({width,height:640});
   assert.deepStrictEqual(await p.evaluate(()=>cards.map(c=>c.getGridOptions().rows)),[1,2,3]);
   assert(await p.evaluate(()=>cards.every(c=>c.$('open').scrollWidth<=c.$('open').clientWidth+1&&c.$('open').scrollHeight<=c.$('open').clientHeight+1)));
   assert(await p.evaluate(()=>cards[2].$('facts').innerText.includes('40.1 ℃')));
   if(width===390)await p.screenshot({path:path.join(__dirname,'embedded.png'),clip:{x:0,y:0,width,height:await p.evaluate(()=>document.body.offsetHeight)}});
  }
  assert(await p.evaluate(()=>{
   const c=cards[2];
   c.setConfig({entities:{powerState:'sensor.renamed'}});
   c.hass={...c.h,states:{...c.h.states,'sensor.renamed':{state:'1'}}};
   c.$('open').click();
   return c.$('status').textContent.includes('待选择')&&!c.$('more').hidden
  }));
  assert.deepEqual(await p.evaluate(()=>calls),[]);
  assert.deepEqual(errors,[]);
  console.log('Card picker and three layouts: editor, legacy mapping, automatic readings, confirmation, reconnect and 3 widths passed');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
