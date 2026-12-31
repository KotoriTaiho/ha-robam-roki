/* UI · 洗碗机共用布局。保留旧卡片名、实体和服务，程序选择仅暂存于浏览器。 */
(()=>{
const version='1.14.0';
const stateId="sensor.w76g2_panel";
// levels 描述可读档位，只有 level_limits 明确列出的项目才允许写入。
function compatibleMenu(a){
 const c=a?.catalog;
 if(a?.version!==version||!c?.label||!Array.isArray(c.order)||!Array.isArray(c.actions)||
    !Array.isArray(c.wash)||!c.names||!c.extras||!c.levels||!a.level_limits||!a.programs)return false;
 return c.order.every(k=>c.names[k]&&Array.isArray(a.programs[k])&&a.programs[k].every(x=>c.extras[x]))&&
   Object.values(c.levels).every(s=>Array.isArray(s)&&s.length===4&&s[0]&&s[1]&&s[2]&&Number.isInteger(s[3])&&s[3]>=0&&s[3]<=255)&&
   Object.entries(a.level_limits).every(([op,max])=>c.levels[op]?.[3]===max)
}
function degrees(raw){
 return Number.isInteger(raw)&&raw>0&&raw<1000?(raw/10).toFixed(1)+' ℃':'未知'
}
const bookingLabels={start_now:'立即工作',cancel_schedule:'结束预约'};
const actionNames={pause:'暂停',resume:'继续',stop:'停止',schedule:'预约启动',...bookingLabels};
function nextTarget(value,now=Math.floor(Date.now()/1000)){
 if(!/^([01]\d|2[0-3]):[0-5]\d$/.test(value))return null;
 const [h,m]=value.split(':').map(Number);
 const midnight=Math.floor((now+28800)/86400)*86400-28800;
 const t=midnight+h*3600+m*60;
 return t<=now?t+86400:t;
}
const displayTime=t=>new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(t*1000));
const icon=n=>'<ha-icon icon="mdi:'+n+'"></ha-icon>';
const elapsed=s=>(s>=60?Math.floor(s/60)+'分':'')+(s%60?s%60+'秒':'');
// 只在查看历史时按快照时间累计。风机、温度提示的变化不会重新起算阶段。
function phaseTimes({start,end,steps,partial,uncertain}){
 if(partial||uncertain||!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||end<=start||
     !Array.isArray(steps)||steps[0]?.time!==start||steps[0].progress!==0)return [];
 const spans=new Map();
 for(const [i,s] of steps.entries()){
  const until=i+1<steps.length?steps[i+1]?.time:end;
  if(!Number.isSafeInteger(until)||until<s.time||until>end)return [];
  const phase=s.power===3?'暂停':s.power===2&&Number.isInteger(s.progress)&&s.phase!=='运行中'?
    ['洗涤',/洗涤或漂洗|主洗/.test(s.phase)?'洗涤或漂洗':'漂洗','烘干'][s.progress]:null;
  if(!phase)return [];
  if(until>s.time)spans.set(phase,(spans.get(phase)||0)+until-s.time)
 }
 return [...spans]
}
// 三种预设只改变入口，控制弹窗和服务调用始终共用。
const layouts={
 standard:['标准','名称和运行状态',2],
 compact:['紧凑','单行摘要',1],
 detail:['详情','运行数据或耗材提示',3]
};
const layoutOf=c=>Object.hasOwn(layouts,c?.layout)?c.layout:'standard';
class WEditor extends HTMLElement {
 constructor(){
  super();
  const root=this.attachShadow({mode:'open'});
  root.innerHTML='<style>fieldset{border:0;margin:0;padding:12px 0}legend{font-weight:600}label{display:flex;gap:12px;align-items:center;cursor:pointer;padding:12px;border:1px solid var(--divider-color,#9995);border-radius:12px;margin:6px 0}label:has(:checked){border-color:var(--primary-color,#048074)}input{accent-color:var(--primary-color,#048074)}small{display:block;color:var(--secondary-text-color);margin-top:3px}</style><fieldset><legend>卡片布局</legend>'+
   Object.entries(layouts).map(([key,[name,hint]])=>'<label><input type="radio" name="layout" value="'+key+'"><span>'+name+'<small>'+hint+'</small></span></label>').join('')+'</fieldset>';
  root.addEventListener('change',e=>{
   this.cfg={...this.cfg,layout:e.target.value};
   this.dispatchEvent(new CustomEvent('config-changed',{detail:{config:this.cfg},bubbles:true,composed:true}))
  })
 }
 setConfig(c){
  this.cfg=c;
  this.shadowRoot.querySelector('input[value="'+layoutOf(c)+'"]').checked=true
 }
}
class WPanel extends HTMLElement {
 static getConfigElement(){return document.createElement('w76g2-panel-editor')}
 static getStubConfig(){return {layout:'standard'}}
 constructor(){
  super();this.attachShadow({mode:'open'});this.$=id=>this.shadowRoot.getElementById(id);
  this.m=0;this.x=0;this.busy=false;this.trial=null;this.initialized=false;
 }
 setConfig(c){
  this.cfg=c;this.watched=Object.values(c.entities||{});this.inputs=null;
  if(!this.initialized)this.make();
  // HA 分区视图会设置组件的 layout 属性，卡片自己的预设需单独保存。
  this.cardLayout=layoutOf(c);
  this.$('open').className=this.cardLayout;
  this.$('more').hidden=!c.entities;
  this.draw()
 }
 getCardSize(){return layouts[this.cardLayout||'standard'][2]}
 getGridOptions(){const rows=this.getCardSize();return {columns:12,rows,min_columns:6,min_rows:rows}}
 set hass(h){
  this.h=h;
  if(!this.cfg)return;
  const panel=h.states[stateId],a=panel?.attributes;
  const values=[h.connected,panel,a?.version,a?.catalog,a?.level_limits,a?.programs,a?.cycle_minutes,a?.seen,a?.report,a?.wash,a?.session,panel?.state,
    a?.readings,...this.watched.map(id=>h.states[id]?.state)];
  if(this.inputs&&values.length===this.inputs.length&&values.every((v,i)=>v===this.inputs[i]))return;
  this.inputs=values;this.draw()
 }
 connectedCallback(){this.draw()}
 disconnectedCallback(){clearTimeout(this.timer);this.cancel();this.resetHold?.();this.$('levels')?.close();this.$('usage')?.close()}
 make(){
 this.initialized=true;
 this.shadowRoot.innerHTML='<style>'+
 ':host{display:block;height:100%;--sea:#047970;--pale:color-mix(in srgb,var(--sea) 9%,var(--card-background-color,#fff));color:var(--primary-text-color)}*{box-sizing:border-box}ha-card{height:100%;overflow:hidden}button,select{font:inherit;color:inherit;cursor:pointer;touch-action:manipulation;border:0;background:none}button{display:flex;align-items:center;justify-content:center;gap:7px;font-weight:550;border-radius:13px;min-height:44px}button:disabled,select:disabled{opacity:.48;cursor:default}button:focus-visible,select:focus-visible{outline:3px solid #43b5ae;outline-offset:2px}button:not(:disabled):hover{filter:brightness(.95)}button:not(:disabled):active{transform:scale(.99)}[hidden]{display:none!important}'+
 '#open{width:100%;height:100%;justify-content:flex-start;text-align:left;padding:14px 18px;gap:13px}.glyph{display:grid;place-content:center;width:44px;height:44px;border-radius:50%;background:var(--pale);color:#16948b;flex-shrink:0}.grow{flex:1;min-width:0}strong{font-size:16px;line-height:1.5}small,.small{display:block;font-size:12px;line-height:1.5;color:var(--secondary-text-color,#66757a);font-weight:400}#summary{font-size:13px;margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.arrow{color:var(--secondary-text-color)}'+
 'dialog{color:inherit;background:var(--card-background-color,#fff);border:1px solid var(--divider-color,#ddd);border-radius:24px;width:min(440px,calc(100vw - 20px));max-height:92dvh;padding:20px;margin:auto;box-shadow:0 16px 70px #0002;overflow:auto;overscroll-behavior:contain}dialog::backdrop{background:#091b2b66}header,.row,footer{display:flex;align-items:center;justify-content:space-between;gap:10px}header strong{font-size:20px}header button{width:38px;min-height:38px}.state{margin:16px 0;background:var(--pale);padding:13px 14px;border-radius:16px}.state strong{font-size:18px}#detail{white-space:pre-line}#power,#yes,#start{background:var(--sea);color:white;padding:0 16px}#power{flex-shrink:0}#detail{margin-top:3px}h3{font-size:14px;margin:0;font-weight:600}.supplies{display:grid;grid-template-columns:repeat(var(--supply-count,3),1fr);gap:8px;margin:10px 0 15px}.supplies div{border:1px solid var(--divider-color,#ddd);padding:12px 8px;border-radius:12px;min-width:0}.supplies b{display:block;font-size:14px;line-height:1.6;margin-top:3px}.warning{color:#ce6505}.picks{display:grid;grid-template-columns:1fr 1fr;gap:10px}label{font-weight:550;font-size:14px}select{display:block;border:1px solid var(--divider-color,#ddd);border-radius:12px;background:var(--card-background-color,#fff);width:100%;margin:7px 0;padding:10px 6px;height:46px;font-size:16px}.ok{color:#159789}#hint{margin-top:8px;min-height:20px;line-height:1.55;font-size:13px}#msg{font-size:13px;line-height:1.55;margin-top:10px}footer{margin-top:14px}#start,#yes{flex:1}#more,#no{background:var(--pale);padding:0 14px}#refresh{font-size:12px;min-height:32px;color:#16948b;--mdc-icon-size:16px}#confirm{width:min(365px,calc(100vw - 32px))}#confirm h2{font-size:20px;margin:0 0 12px}#choice{font-size:18px;margin:14px 0}#caution{line-height:1.65;font-size:14px;white-space:pre-line}.line{margin:14px 0;border-top:1px solid var(--divider-color,#ddd)}@media(max-width:365px){dialog{padding:14px}.supplies{gap:4px}.supplies div{padding:9px 5px}}'+
 '#ops{display:grid;grid-template-columns:1fr 1fr;gap:10px}#pause{background:var(--sea);color:white}#stop{color:#c04432;border:1px solid #c0443266;touch-action:none;user-select:none;-webkit-touch-callout:none}#stop.holding{animation:hold 1.5s linear forwards;background:linear-gradient(#df51382a,#df51382a) left/0% 100% no-repeat}@keyframes hold{to{background-size:100% 100%}}#pause[hidden]+#stop{grid-column:1/-1}#duration{margin-top:6px}#duration:empty,#msg:empty{display:none}'+
 '#logs{color:var(--sea);background:var(--pale);padding:0 10px}#history article{padding:14px 0;border-bottom:1px solid var(--divider-color,#ddd);font-size:14px;line-height:1.65}#history article b{display:block}#list{overflow-wrap:anywhere}#history header{position:sticky;top:-1px;background:var(--card-background-color,#fff);padding-bottom:8px}#history small{font-size:13px}#history .row{flex-wrap:wrap;gap:5px}footer{flex-wrap:wrap}#start{min-width:95px}'+
 '#booking{margin:10px 0 0;padding:8px 10px;border-radius:12px;background:var(--pale)}#booking label{display:flex;gap:7px;align-items:center;min-height:32px;cursor:pointer}#book{accent-color:var(--sea);width:18px;height:18px;margin:0}#when{max-width:52%;background:var(--card-background-color,#fff);color:inherit;font-size:16px;border:1px solid var(--divider-color,#ddd);border-radius:10px;padding:6px;min-width:0}#booking small{margin-top:5px}#booking .row{flex-wrap:wrap;gap:4px}'+
 '#manage{display:grid;grid-template-columns:1fr 1fr;gap:10px}#start_now{background:var(--sea);color:white}#cancel_schedule{border:1px solid #c0443266;color:#c04432}'+
 '#editLevels{background:var(--pale);color:var(--sea);min-height:34px;font-size:13px;padding:0 10px;margin-left:auto;margin-right:6px}#levels{width:min(370px,calc(100vw - 24px))}#levels .picks{margin:16px 0 12px}#levelText{background:var(--pale);padding:12px;border-radius:12px;line-height:1.6;font-size:14px;margin-bottom:12px}#saveLevel{flex:1;background:var(--sea);color:white}#dropLevel{background:var(--pale);padding:0 20px}'+
 '#usageButton{display:flex;width:100%;justify-content:space-between;gap:8px;background:transparent;color:var(--sea);padding:0 2px;min-height:38px;font-size:14px;border-bottom:1px solid var(--divider-color,#ddd);border-radius:0;margin:-4px 0 12px}#usageButton small{font-weight:400}#usage h3{margin:18px 0 6px}#usage .supplies{grid-template-columns:repeat(min(2,var(--supply-count,3)),1fr)}#usage .supplies b{font-size:18px}#usage article{font-size:14px;border-bottom:1px solid var(--divider-color,#ddd);padding:12px 0;line-height:1.65}#usage details{margin:8px 0;font-size:13px}#usage summary{color:var(--sea);cursor:pointer}#usage small{line-height:1.65;overflow-wrap:anywhere}#usage header{position:sticky;top:0;background:var(--card-background-color,#fff)}'+
 '#usage .row{flex-wrap:wrap;gap:4px 10px}#usage header{z-index:1}#usage select{width:auto;max-width:55%;margin:0;padding:5px 8px;height:36px;font-size:13px}.cycles{margin:16px 0 6px}.cycles h3{margin:0!important}.timebar,.durations{display:flex;gap:2px}.timebar{height:7px;margin:10px 0 7px;overflow:hidden;border-radius:6px}.durations{flex-wrap:wrap;gap:4px 12px}.durations i{display:inline-block;border-radius:50%;height:8px;width:8px;margin-right:4px}#usage .use{margin:3px 0;color:var(--secondary-text-color,#66757a);font-size:13px}#usage .duration{font-weight:600;color:var(--primary-text-color);font-variant-numeric:tabular-nums}'+
 'ha-card{display:block}#open.compact{padding:0 12px;gap:8px;min-height:44px}.compact .glyph{width:30px;height:30px;--mdc-icon-size:19px}.compact .grow{display:flex;align-items:center;gap:10px}.compact strong{flex-shrink:0;font-size:14px}.compact #summary{margin:0;flex:1;text-align:right}.compact .arrow{display:none}'+
 '#facts{display:none}#open.detail{display:grid;grid-template-columns:auto 1fr auto;gap:10px 12px;padding:14px 16px}.detail #facts{grid-column:1/-1;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));width:100%;padding:10px 0;background:var(--pale);border-radius:13px;text-align:center}.detail #facts span+span{border-left:1px solid var(--divider-color,#9994)}#facts b{display:block;font-size:14px;line-height:1.6;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}'+
 '</style><ha-card><button id="open"><span class="glyph">'+icon('dishwasher')+'</span><span class="grow"><strong>洗碗机</strong><small id="summary">读取状态中</small></span><span class="arrow">'+icon('chevron-right')+'</span><span id="facts">'+[0,1,2].map(i=>'<span><small id="label'+i+'"></small><b id="value'+i+'"></b></span>').join('')+'</span></button></ha-card>'+
 '<dialog id="panel" aria-label="洗碗机控制"><header><div><strong>洗碗机</strong><small id="model"></small></div><button id="close" aria-label="关闭">'+icon('close')+'</button></header>'+
 '<div class="state row"><div><strong id="status"></strong><small id="detail"></small></div><button id="power">'+icon('power')+'开机</button><button id="off" hidden style="flex-shrink:0;color:#bd4134;border:1px solid #bd413461;padding:0 15px">'+icon('power')+'关机</button></div>'+
 '<button id="usageButton"><span>洗涤统计</span><small>耗水 · 耗电 · 阶段记录　›</small></button>'+
 '<div class="row"><h3 id="suppliesTitle">耗材状态</h3><button id="editLevels">档位设置</button><button id="refresh">'+icon('refresh')+'刷新</button></div><div class="supplies" id="supplies"><div><small>光亮剂</small><b id="rinse"></b><small id="rlevel"></small></div><div><small>洗涤剂</small><b id="liquid"></b><small id="dose"></small></div><div><small>洗碗盐</small><b id="salt"></b><small id="slevel"></small></div></div>'+
 '<div id="ops" hidden><button id="pause">暂停</button><button id="stop">长按停止</button></div>'+
 '<div id="manage" hidden><button id="start_now">立即工作</button><button id="cancel_schedule">结束预约</button></div>'+
 '<div class="picks"><label>程序<select id="program"></select></label><label>附加功能<select id="extra"></select></label></div>'+
 '<small id="duration"></small>'+
 '<div id="booking" hidden><div class="row"><label><input type="checkbox" id="book">预约启动</label><input id="when" aria-label="预约时间（北京时间）" type="time" step="60" hidden></div><small id="preview" hidden></small></div>'+
 '<div id="hint"></div><div role="status" id="msg"></div>'+
 '<footer><button id="more">更多状态</button><button id="logs">控制记录</button><button id="start">启动程序</button></footer></dialog>'+
 '<dialog id="levels" aria-label="档位设置"><header><strong>档位设置</strong><button id="closeLevels" aria-label="关闭档位设置">'+icon('close')+'</button></header>'+
 '<div class="picks"><label>耗材<select id="material"></select></label><label>目标档位<select id="newLevel"></select></label></div>'+
 '<div id="levelText" role="status"></div><small id="doseInfo"></small><small>保存后会更改机身设置，不会开机或启动程序。</small>'+
 '<footer><button id="dropLevel">取消</button><button id="saveLevel">保存档位</button></footer></dialog>'+
 '<dialog id="usage" aria-label="洗涤统计"><header><strong>洗涤统计</strong><button id="usageBack" aria-label="返回洗碗机">'+icon('close')+'</button></header><div id="usageBody"></div></dialog>'+
 '<dialog id="history" aria-label="控制记录"><header><strong>控制记录</strong><button id="back" aria-label="返回">'+icon('close')+'</button></header>'+
 '<small>最近 50 次 · 北京时间 · 仅记录本面板控制</small><div id="list" aria-live="polite"></div></dialog>'+
 '<dialog id="confirm" aria-label="确认启动"><h2>确认启动程序？</h2><div class="line"></div><strong id="choice"></strong><small id="check"></small><p id="caution"></p><footer><button id="no" autofocus>取消</button><button id="yes">确认启动</button></footer></dialog>';
 const q=this.$;
 q('logs').onclick=()=>this.showHistory();
 q('usageButton').onclick=()=>this.showUsage();
 q('usageBack').onclick=()=>q('usage').close();
 const selectLevel=()=>{
  const op=q('material').value,spec=this.catalog.levels?.[op];
  if(!spec||!this.compatible||this.a.level_limits?.[op]!==spec[3])return;
  const limit=spec[3],expected=this.levelState[op];
  const opts=Array.from({length:limit+1},(_,n)=>new Option(n+' 档',String(n)));
  q('newLevel').replaceChildren(...opts);
  q('newLevel').value=String(expected);
  this.edit={operation:op,expected,session:this.a.session};
  this.draw()
 };
 q('editLevels').onclick=()=>{
  this.draw();if(q('editLevels').disabled)return;
  this.resetHold();q('material').selectedIndex=0;q('levels').showModal();selectLevel()
 };
 q('material').onchange=selectLevel;
 q('newLevel').onchange=()=>this.draw();
 q('dropLevel').onclick=q('closeLevels').onclick=()=>q('levels').close();
 q('levels').onclose=()=>{if(!q('levels').open)this.edit=null};
 q('saveLevel').onclick=()=>{
  this.draw();if(q('saveLevel').disabled||!this.edit||!q('levels').open)return;
  const data={...this.edit,level:Number(q('newLevel').value),confirmed:true};
  this.edit=null;q('levels').close();this.action(data)
 };
 q('back').onclick=()=>q('history').close();
 q('history').onclose=()=>{this.viewToken=null;q('list').replaceChildren()};
 const stop=q('stop');
 this.resetHold=()=>{clearTimeout(this.holdId);this.held=null;stop.classList.remove('holding');stop.textContent='长按停止'};
 const begin=()=>{
  if(this.held||!this.running||stop.disabled||!q('panel').open)return;
  this.held={...this.running,operation:'stop',held:true};stop.classList.add('holding');stop.textContent='松开取消';
  this.holdId=setTimeout(()=>{
   this.draw();const prior=this.held;this.resetHold();
   if(prior&&!stop.disabled&&q('panel').open&&!document.hidden&&document.hasFocus())this.action(prior)
  },1500)
 };
 stop.onpointerdown=e=>{if(e.isPrimary&&e.button===0){stop.focus();stop.setPointerCapture(e.pointerId);begin()}};
 stop.onpointermove=e=>{const r=stop.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)this.resetHold()};
 stop.oncontextmenu=e=>e.preventDefault();
 stop.onkeydown=e=>{if([' ','Enter'].includes(e.key)){e.preventDefault();if(!e.repeat)begin()}};
 stop.onpointerup=stop.onpointercancel=stop.onlostpointercapture=stop.onkeyup=stop.onblur=this.resetHold;
 q('pause').onclick=()=>{
  const before=this.running;this.draw();
  if(!before||q('pause').disabled||!this.running||before.expected!==this.running.expected||before.mode!==this.running.mode||before.session!==this.running.session)return;
  this.action({...before,operation:before.expected===2?'pause':'resume'})
 };
 q('open').onclick=()=>{if(this.preview)return;this.error='';q('panel').showModal();this.draw()};
 q('close').onclick=()=>q('panel').close();
 this.resetBooking=()=>{q('book').checked=false;q('when').value='';this.target=null};
 q('panel').onclose=()=>{q('levels').close();this.resetHold();this.cancel();this.resetBooking();this.m=this.x=0;this.draw()};
 q('more').onclick=()=>{q('panel').close();history.pushState(null,'','/lovelace/more');window.dispatchEvent(new Event('location-changed'))};
 q('power').onclick=()=>{
  this.draw();
  if(!q('power').hidden&&!q('power').disabled&&!this.trial)this.action({operation:'power'})
 };
 q('off').onclick=()=>{
  const session=this.a.session;
  this.draw();
  if(q('off').hidden||q('off').disabled||session!==this.a.session||this.trial)return;
  this.action({operation:'power_off',session})
 };
 q('refresh').onclick=()=>{
  this.draw();
  if(!q('refresh').disabled)return this.action({operation:'read'})
 };
 q('program').onchange=()=>{this.m=Number(q('program').value);this.x=0;this.error='';this.resetBooking();this.draw()};
 q('book').onchange=()=>{if(!q('book').checked)this.resetBooking();this.draw()};
 q('when').oninput=q('when').onchange=()=>{this.target=nextTarget(q('when').value);this.draw()};
 q('extra').onchange=()=>{this.x=Number(q('extra').value);this.draw()};
 for(const [operation,label] of Object.entries(bookingLabels))q(operation).onclick=()=>{
  this.draw();
  if(!this.reservation||q(operation).disabled||this.trial)return;
  const {names,extras,clean,wash}=this.catalog;
  const {mode,extra,delay}=this.reservation,immediate=operation==='start_now';
  this.trial={...this.reservation,operation,confirmed:true};
  q('confirm').querySelector('h2').textContent=immediate?'现在开始工作？':'结束本次预约？';
  q('confirm').setAttribute('aria-label',label);
  q('yes').textContent=immediate?'确认立即工作':'确认结束预约';
  q('choice').textContent=names[mode]+(extra?' ＋ '+extras[extra]:'');
  q('check').textContent='预约剩余 '+delay+' 分钟';
  q('caution').textContent=immediate?
   '将跳过等待，立即运行已预约的程序。请确认机门已关好，门前无遮挡。'+
   (mode===clean?'\n请按机身说明做好自清洁准备。':this.lowLiquid&&wash.includes(mode)?'\n缺洗碗液，请核对洗涤剂。':''):
   '将取消这次预约并关机，设备不会按原预约时间启动。';
  q('confirm').showModal()
 };
 q('start').onclick=()=>{
  this.draw();if(q('start').disabled||this.trial)return;
  const {names,extras,clean,door,wash}=this.catalog;
  const booking=q('book').checked;
  this.trial={operation:booking?'schedule':'start',mode:this.m,extra:this.x,confirmed:true,session:this.a.session};
  if(booking)this.trial.target=this.target;
  q('confirm').querySelector('h2').textContent=booking?'确认预约启动？':'确认启动程序？';
  q('confirm').setAttribute('aria-label',booking?'确认预约':'确认启动');
  q('yes').textContent=booking?'确认预约':'确认启动';
  q('choice').textContent=names[this.m]+(this.x?' ＋ '+extras[this.x]:'');
  q('check').textContent=q('duration').textContent;
  q('caution').textContent=(booking?'目标 '+displayTime(this.target)+'（北京时间）\n请核对预约倒计时。若机器忽略预约，可能立即启动。\n':'')+
  (this.m===clean?'自清洁前请确认已按机身说明做好准备。':this.m===door?'机门将自动打开，请确认门前无遮挡。':!wash.includes(this.m)?'请确认机门已关好，门前无遮挡。':'请确认餐具和洗涤剂已放好，机门已关好。')+
  (this.lowLiquid&&this.m!==clean&&wash.includes(this.m)?'\n缺洗碗液，请核对洗涤剂。':'');
  q('confirm').showModal();
 };
 q('no').onclick=()=>this.cancel();q('confirm').oncancel=()=>{this.trial=null};
 q('yes').onclick=()=>{
  this.draw();const x=this.trial;if(!x||q(bookingLabels[x.operation]?x.operation:'start').disabled)return;
  this.cancel();this.action(x);
 };
 }
 async showUsage(){
  const {names,extras}=this.catalog;
  const q=this.$,box=q('usageBody'),token=this.usageToken={};
  this.resetHold();box.textContent='正在读取…';q('usage').showModal();q('usage').scrollTop=0;
  try{
   const data=await this.h.callWS({type:'call_service',domain:'robam_roki',service:'w76g2_history',service_data:{scope:'usage'},return_response:true});
   if(this.usageToken!==token||!q('usage').open)return;
   const u=data.response?.usage;
   if(!u){box.textContent='未读取到统计，请核对集成版本。';return}
   const add=(parent,tag,text='',css='')=>{const el=document.createElement(tag);el.textContent=text;el.className=css;parent.append(el);return el};
   const amount=(r,k)=>Number.isSafeInteger(r?.[k])&&r[k]>0?
    (k==='ml'?(r[k]/1000)+' L':(r[k]/1000).toFixed(2)+' kWh'):'暂无数据';
   const time=t=>displayTime(t),detail=(parent,row)=>{
    const wrap=add(parent,'details');add(wrap,'summary','阶段记录');
    const context=[row.minutes>0?'设定 '+row.minutes+' 分钟':'',
     row.extra===0?'无附加项':row.extra!=null?(extras[row.extra]||'附加码 '+row.extra):''].filter(Boolean);
    if(context.length)add(wrap,'small',context.join(' · '));
    if(row.partial)add(wrap,'small','仅记录接入后的阶段');
    for(const s of row.steps||[])add(wrap,'small',[time(s.time),s.phase,s.hint?s.hint+'（推测）':'',
     s.progress!=null?'进度 '+s.progress:'',s.left!=null?'剩余 '+s.left+' 分钟':'',
     degrees(s.temperature_raw),s.fan===1?'风机上报运行':s.fan===0?'风机未运行':'',
     s.door!=null?'门锁 '+s.door:'',s.auto!=null?'自动门 '+s.auto:''
    ].filter(Boolean).join(' · '));
   };
   box.replaceChildren();
   if(u.failed)add(box,'small','采集异常，请检查集成日志。','warning');
   add(box,'h3','最近上报');
   const grid=add(box,'div','','supplies');
   for(const [k,title] of [['ml','耗水'],['wh','耗电']]){
    const r=u.last?.[k],cell=add(grid,'div');
    add(cell,'small',title);add(cell,'b',amount({[k]:r?.value},k));
    add(cell,'small',r?time(r.at):'等候完成上报');
    add(cell,'small','本月 '+amount(u.monthly,k));
    add(cell,'small','累计 '+amount(u.total,k)+'（'+(u.total?.[k+'_count']||0)+' 次）')
   }
   add(box,'small','水、电分别保留最近非零读数。仅在匹配到正常结束的洗涤时累计。');
   if(u.active){add(box,'h3','当前 · '+names[u.active.mode]);detail(box,u.active)}
   const recent=u.recent||[],heading=add(box,'div','','row cycles');
   add(heading,'h3','最近洗涤');
   if(!recent.length){add(box,'small','还没有结束记录。下次正常洗涤时自动采集。');return}
   const filter=add(heading,'select','');
   filter.setAttribute('aria-label','按程序筛选最近洗涤');
   filter.add(new Option('全部程序',''));
   for(const m of new Set(recent.map(r=>r.mode)))filter.add(new Option(names[m]||'程序 '+m,m));
   const average=add(box,'small',''),list=add(box,'div','');
   const colors={'洗涤':'#09877b','漂洗':'#528ecf','洗涤或漂洗':'#7986ba','烘干':'#d99331','暂停':'#939da3'};
   const render=row=>{
    const item=add(list,'article'),head=add(item,'div','','row');
    const extra=row.extra>0?' ＋ '+(extras[row.extra]||'附加码 '+row.extra):'';
    add(head,'b',(names[row.mode]||'洗涤')+extra);add(head,'small',time(row.end));
    const use=add(item,'div','','use');
    if(!row.partial&&!row.uncertain&&Number.isSafeInteger(row.start)&&Number.isSafeInteger(row.end)&&row.end>row.start)
     add(use,'span','用时 '+elapsed(row.end-row.start)+'　','duration');
    if(row.ml||row.wh)add(use,'span','水 '+amount(row,'ml')+'　电 '+amount(row,'wh'));
    else add(item,'small',row.conflict?'完成事件冲突，未计入':row.uncertain?'结束状态待核对':'未收到可识别的用量数据');
    const parts=phaseTimes(row);
    if(parts.length){
     const bar=add(item,'div','','timebar'),legend=add(item,'div','','durations');
     for(const [name,seconds] of parts){
      const segment=add(bar,'span',''),label=add(legend,'small','');
      segment.style.flex=seconds;
      segment.style.background=add(label,'i','').style.background=colors[name];
      label.append(name+' '+elapsed(seconds))
     }
    }
    detail(item,row)
   };
   // 仅筛选本次已取回的最近记录。水电可能缺一项，分别按有效样本计算。
   filter.onchange=()=>{
    const rows=recent.filter(r=>!filter.value||String(r.mode)===filter.value);
    const mean=(k,title)=>{
     const values=rows.filter(r=>!r.partial&&!r.uncertain&&!r.conflict&&Number.isSafeInteger(r[k])&&r[k]>0).map(r=>r[k]);
     if(!values.length)return '';
     const n=values.reduce((a,b)=>a+b)/values.length/1000;
     return title+n.toFixed(2)+(k==='ml'?' L':' kWh')+'（'+values.length+'次）'
    };
    average.textContent=filter.value?[mean('ml','平均水量 '),mean('wh','平均电量 ')].filter(Boolean).join(' · '):'近 '+recent.length+' 次 · 阶段时长按记录时间计算';
    list.replaceChildren();rows.forEach(render)
   };
   filter.onchange()
  }catch(e){if(this.usageToken===token)box.textContent='无法读取，请检查管理员权限及集成连接。'}
 }
 async showHistory(){
  const {names,extras,levels,door}=this.catalog;
  const q=this.$,list=q('list'),token=this.viewToken={};
  this.resetHold();list.textContent='正在读取…';q('history').showModal();q('history').scrollTop=0;
  try{
   const data=await this.h.callWS({type:'call_service',domain:'robam_roki',service:'w76g2_history',service_data:{scope:'records'},return_response:true});
   if(this.viewToken!==token)return;
   const rows=data.response.records;
   const add=(parent,tag,text,css='')=>{const el=document.createElement(tag);el.textContent=text;el.className=css;parent.append(el);return el};
   const program=m=>names[m]||('程序 '+m);
   const extra=n=>extras[n]||('附加 '+n);
   const date=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false});
   const describe=v=>{
    const parts=[v.power===2&&v.reserved&&v.delay>0?'预约中':({0:'关机',1:'已开机',2:'运行',3:'暂停',4:'已完成'})[v.power]||'未知'];
    if([2,3].includes(v.power)){
     parts.push(program(v.mode));
     if(v.mode!==door)parts.push(v.extra==null?'附加未知':extra(v.extra));
     if(v.minutes>0)parts.push('设定 '+v.minutes+' 分钟');
     if(v.mode===door)parts.push('风机 '+v.fan,'自动门 '+v.auto)
    }
    if(v.fan===1&&v.mode!==door)parts.push('风机上报开启');
    if(v.detergent_level!=null)parts.push('洗涤剂 '+v.detergent_level+' 档');
    if(v.power===2&&!v.reserved&&!v.delay&&!v.alarm&&v.left>0&&v.left<1440){
     if(v.progress!=null)parts.push('进度 '+v.progress)
    }
    if(v.temperature_raw!=null)parts.push('水温 '+degrees(v.temperature_raw));
    if(v.alarm)parts.push('报警 '+v.alarm);
    if(v.salt===1)parts.push('缺盐提示（待核实）');
    if(v.rinse===1)parts.push('缺光亮剂');
    if(v.liquid_flag===1)parts.push('缺洗碗液');
    if(v.lock)parts.push('童锁');
    if(v.door)parts.push('门锁状态 '+v.door);
    if(v.reserved||v.delay)parts.push(v.power===0?'关机后保留预约字段':'预约设定 '+(v.scheduled??'—')+' 分钟','剩余字段 '+v.delay+' 分钟');
    return parts.join(' · ')
   };
   list.replaceChildren();
   if(data.response.save_failed)add(list,'small','最近一次写入失败，部分记录仅在内存中。','warning');
   if(!rows.length)add(list,'p','暂无新记录。');
   for(const r of rows){
    const item=add(list,'article',''),top=add(item,'div','','row');
    add(top,'small',date.format(new Date(r.time*1000)));
    const status={matched:'回读相符',mismatch:'回读不符',unconfirmed:'相符但缺回执',blocked:'检查未通过',timeout:'超时',refused:'设备拒绝',error:'异常'};
    add(top,'b',status[r.result]||'未确认',r.result==='matched'?'ok':'warning');
    const setting=levels[r.operation];
    const title=setting?setting[0]+'调档 · '+r.expected+' → '+r.level+' 档':({power:'开机',power_off:'关机',start:'启动',...actionNames})[r.operation];
    add(item,'b',title+(r.mode?' · '+program(r.mode):'')+(['start','schedule'].includes(r.operation)||bookingLabels[r.operation]?' ＋ '+extra(r.extra):''));
    if(r.operation==='schedule')add(item,'small','目标 '+displayTime(r.target)+(r.requested_delay?' · 请求延迟 '+r.requested_delay+' 分钟':''));
    const phase={precheck:'状态预查',guard:'操作检查',command:'控制请求',readback:'状态回读',done:'已完成核对'};
    const ack={none:['guard','precheck'].includes(r.phase)?'未发控制':'回执未知',ok:'回执成功',timeout:'回执超时',refused:'返回码 '+r.code};
    add(item,'small',phase[r.phase]+' · '+ack[r.ack]);
    const details=v=>describe(v)+(setting?' · 光亮剂 '+(v.rinse_level??'—')+' 档 · 洗碗盐 '+(v.salt_level??'—')+' 档':'');
    if(r.before)add(item,'small','操作前　'+details(r.before));
    if(r.after)add(item,'div','回读　'+details(r.after))
   }
  }catch(e){if(this.viewToken===token)list.textContent='无法读取，请检查管理员权限及集成连接。'}
 }
 cancel(){this.trial=null;if(this.$('confirm')?.open)this.$('confirm').close()}
 async action(data){
  // 弹窗或长按期间面板可能被替换，发送前重新核对当前版本、能力和会话。
  this.draw();
  if(this.preview||this.busy||!this.compatible||this.h.connected===false||this.h.states[stateId]?.state!=='idle')return;
  const op=data.operation;
  if(op==='read'){
   if(this.$('refresh').disabled)return
  }else{
   if(!this.catalog.actions.includes(op)&&!Object.hasOwn(this.a.level_limits,op))return;
   if(op!=='power'&&(!data.session||data.session!==this.a.session))return
  }
  this.busy=true;this.error='';this.draw();
  try{await this.h.callWS({type:'call_service',domain:'robam_roki',service:'w76g2_control',service_data:data})}
  catch(e){this.error=e.message||'操作未确认，请核对洗碗机状态'}
  finally{this.busy=false;this.draw()}
 }
 options(id,keys,labels){
  const el=this.$(id), sig=JSON.stringify(keys.map(k=>[k,labels[k]]));
  if(el.dataset.keys!==sig){
    el.replaceChildren(...keys.map(k=>new Option(labels[k],String(k))));
    el.dataset.keys=sig
  }
 }
 draw(){
  if(!this.h||!this.cfg||!this.initialized)return;
  const h=this.h,q=this.$,s=h.states[stateId],a=this.a=s?.attributes||{};
  // 旧卡片显式指定的实体优先。新卡片自动绑定后端选中的设备。
  const reading=k=>this.cfg.entities?.[k]?h.states[this.cfg.entities[k]]?.state:a.readings?.[k];
  const raw=k=>{const v=reading(k);return v!=null&&/^\d+$/.test(v)?Number(v):null};
  const ms=Date.now(),expires=Number(a.seen)*1000+34000;
  const fresh=!!a.report&&Math.abs(ms-Number(a.seen)*1000)<34000;
  clearTimeout(this.timer);
  const wake=at=>{if(this.isConnected)this.timer=setTimeout(()=>this.draw(),Math.max(1,at-ms+5))};
  if(fresh)wake(expires);
  const get=(field,k)=>fresh&&a.report[field]!=null?a.report[field]:raw(k);
  const p=get('power','powerState'),mode=get('mode','workMode'),left=get('left','workRemainSeconds');
  const off=p===0,ready=p===1,busy=this.busy||s?.state==='busy';
  const connected=h.connected!==false&&['idle','busy'].includes(s?.state)&&p!==null;
  const remaining=get('delay','reservationRemainingTime'),flag=get('reserved','reservationSwitch'),scheduled=get('scheduled','reservationSettingTime');
  const residual=off&&mode===0&&left===0&&flag===1&&remaining>0&&remaining<=scheduled&&scheduled<=1440;
  const reserved=!residual&&(flag===1||remaining>0);
  // 机型菜单来自当前设备。缺配置或版本不匹配时关闭写入口，后端独立校验所有参数。
  const compatible=this.compatible=compatibleMenu(a);
  const catalog=this.catalog=compatible?a.catalog:{};
  const {names={},extras={},cycle={},levels={},order=[],wash=[],door,actions=[]}=catalog;
  const supports=op=>compatible&&actions.includes(op);
  const programs=compatible?a.programs:{},can=supports('start')&&connected&&ready&&!busy&&!reserved;
  q('model').textContent=catalog.label||'老板洗碗机';
  if(this.m&&!programs[this.m]?.includes(this.x)){this.m=this.x=0;this.resetBooking()}
  if((!ready||reserved)&&!busy){this.m=this.x=0;this.resetBooking()}
  const run=(p===2||p===3)&&!reserved;
  const progress=fresh&&Object.hasOwn(a.report,'progress')?a.report.progress:raw('workProgressState');
  const live=a.wash,washing=compatible&&wash.includes(mode);
  const phase=connected&&washing&&p===2&&flag===0&&remaining===0&&left>0&&left<1440&&get('alarm','alarm')===0&&
   live?.power===2&&live.mode===mode&&live.progress===progress&&[0,1,2].includes(progress)&&
   !['报警','预约中','未知'].includes(live.phase)?live.phase:'';
  const fanIdle=off&&mode===0&&left===0&&get('fan','fanSwitch')===1;
  // 待机风机单独显示，不沿用烘干提示。门位与写入条件仍使用原始读数。
  const idleFanLabel=fanIdle&&flag===0&&remaining===0&&get('alarm','alarm')===0&&
   get('door','doorLockState')===0&&get('auto','automaticDoorState')===0&&catalog.idle_fan;
  const standby=fanIdle?'待机 · '+(idleFanLabel||'风机上报开启'):'关机或待机';
  const title=phase||({0:standby,1:'已开机，待选择',2:'运行中',3:'已暂停',4:'已完成'})[p]||'状态未知';
  const temp=fresh&&Object.hasOwn(a.report,'temperature_raw')?a.report.temperature_raw:raw('currentWaterTemp');
  const now=run?(names[mode]||'程序 '+mode)+(left!=null&&left<1440?' · 剩余 '+left+' 分钟':''):off?'开机后查看耗材和选择程序':ready?'机门与耗材状态见下方':'请查看设备';
  const warning=[['door','doorLockState','请关好机门'],['lock','childLockState','童锁已开启'],['alarm','alarm','设备有报警'],['reserved','reservationSwitch','已有预约'],['auto','automaticDoorState','自动门未复位'],['fan','fanSwitch','风机运行中']].find(([k,id])=>!(residual&&k==='reserved')&&get(k,id)!==0);
  const reason=off&&(mode!==0||left!==0)?'待机状态不完整，请刷新':warning&&!(warning[0]==='fan'&&fanIdle)?(get(warning[0],warning[1])==null?'状态不完整，请刷新':warning[2]):'';
  const liquid=get('liquid_flag','dishwashingLiquidState');
  this.lowLiquid=connected&&!!levels.set_detergent&&liquid===1;
  const countdown=p===2&&flag===1&&remaining>0&&mode>0;
  const appExtra=reading('additionalFunction');
  const extra=fresh&&a.report.extra!=null?a.report.extra:/^\[\d+\]$/.test(appExtra)?Number(appExtra.slice(1,-1)):raw('additionalFunction');
  const booked=countdown?'预约中':'预约状态待确认';
  const bookingDetail=(names[mode]||'请查看设备')+(extra&&extras[extra]?' ＋ '+extras[extra]:'')+(remaining>0?' · 预约剩余 '+remaining+' 分钟':'');
  const summary=!connected?'暂不可用':this.lowLiquid?'缺洗碗液 · '+(reserved?'预约中':run?title+' · '+now:title):
    reserved?booked+' · '+bookingDetail:run?title+' · '+now:off&&!fanIdle?'关机或待机 · 点击打开面板':title;
  const brief=this.cardLayout==='detail'&&connected&&!this.lowLiquid?(reserved?booked:title):
    this.cardLayout==='compact'&&connected&&!reserved&&!this.lowLiquid?
    (run?title+(left!=null&&left<1440?' · '+left+' 分钟':''):title):summary;
  if(q('summary').textContent!==brief)q('summary').textContent=brief;
  if(this.cardLayout==='detail'){
   const supply=(n,low)=>n===1?low:n===0?'未报警':'未知';
   const facts=run||reserved?
    [['程序',names[mode]||'未知'],[reserved?'预约剩余':'剩余时间',reserved?(countdown?remaining+' 分钟':'—'):(left!=null&&left<1440?left+' 分钟':'—')],['水温',washing&&!reserved?degrees(temp):'—']]:
    [['光亮剂',off?'待开机':supply(get('rinse','lackRinseState'),'需补充')],['洗涤剂',off&&!this.lowLiquid?'待开机':supply(liquid,'缺洗碗液')],['洗碗盐',off?'待开机':supply(get('salt','lackSaltState'),'请核对')]];
   facts.forEach(([name,value],i)=>{
    q('label'+i).textContent=name;
    q('value'+i).textContent=connected&&compatible?value:'—'
   })
  }
  if(!q('panel').open)return;
  q('usageButton').disabled=!compatible||!connected;
  q('status').textContent=connected?(idleFanLabel?'待机 · 风机开启':title):'暂不可用';
  const hint=phase&&live.hint&&(progress!==2||get('fan','fanSwitch')===1)?'\n'+live.hint+'（推测）':'';
  q('detail').textContent=run?now+(washing?' · 水温 '+degrees(temp):'')+hint:reason||idleFanLabel||(fanIdle?'风机上报开启 · 仅可开机':now);
  if(connected&&reserved){
   q('status').textContent=booked;q('detail').textContent=bookingDetail
  }
  q('power').hidden=!off||reserved;q('power').disabled=!supports('power')||!connected||busy||!!reason||reserved;
  q('off').hidden=!ready||reserved;
  q('off').disabled=!supports('power_off')||!ready||!connected||busy||!a.session||!compatible||reserved||
   get('lock','childLockState')!==0||get('alarm','alarm')!==0||get('reserved','reservationSwitch')!==0||
   get('auto','automaticDoorState')!==0||(fresh&&a.report.delay>0);
  q('refresh').disabled=!compatible||busy||!s||h.connected===false;
  // 只读档位与可写档位使用同一读数。显式 null 表示该次读数无效，不能回退旧值。
  this.levelState=Object.fromEntries(Object.entries(levels).map(([op,[,field,key,max]])=>{
   const n=fresh&&Object.hasOwn(a.report,field)?a.report[field]:raw(key);
   return [op,connected&&Number.isInteger(n)&&n>=0&&n<=max?n:null]
  }));
  let visible=0;
  for(const [op,id,key,flag] of [['set_rinse','rinse','rlevel','lackRinseState'],['set_detergent','liquid','dose','dishwashingLiquidState'],['set_salt','salt','slevel','lackSaltState']]){
   const tile=q(id).parentElement;
   tile.hidden=!levels[op];
   if(tile.hidden)continue;
   visible++;
   tile.firstElementChild.textContent=levels[op][0];
   const dose=id==='liquid',n=dose?liquid:get(id,flag),l=this.levelState[op];
   const shortage=dose?'缺洗碗液':id==='salt'?'缺盐（待核实）':'需补充';
   const low=connected&&n===1&&(dose||!off);
   q(id).textContent=!connected?'未知':low?shortage:off&&(!dose||n===0)?'待开机':n===0?'未报警':'未知';
   q(id).className=low?'warning':'';
   q(key).textContent=l==null?'档位未知':(dose?'投放 ':'设置 ')+l+' 档'
  }
  q('supplies').style.display=visible?'':'none';
  q('supplies').style.setProperty('--supply-count',String(visible||1));
  q('suppliesTitle').textContent=visible?'耗材状态':'设备状态';
  const materials=Object.keys(levels).filter(op=>Object.hasOwn(a.level_limits,op));
  this.options('material',materials,Object.fromEntries(materials.map(k=>[k,levels[k][0]])));
  q('editLevels').hidden=!materials.length;
  q('editLevels').disabled=!materials.length||busy||!compatible||!connected||!a.session;
  if(q('levels').open&&(!compatible||!materials.includes(this.edit?.operation))){this.edit=null;q('levels').close()}
  if(q('levels').open&&this.edit){
   const {operation:op,expected,session}=this.edit,[name,,,max]=levels[op];
   const choice=q('newLevel').value,level=Number(choice);
   const valid=materials.every(key=>this.levelState[key]!=null);
   const why=q('editLevels').disabled?'请稍后刷新设备状态。':!off?'请先关机，再调整档位。':
    mode!==0||left!==0||flag!==0||remaining!==0||reason||fanIdle?'请在无预约、无报警、机门复位且风机停止后调整。':
    !valid?'档位读数异常，请关闭后刷新。':session!==a.session||expected!==this.levelState[op]?'档位或设备状态已变化，请重新打开。':'';
   q('newLevel').disabled=!!why;
   q('saveLevel').disabled=!!why||choice===''||!Number.isInteger(level)||level<0||level>max||level===expected||op!==q('material').value;
   q('levelText').textContent=why||(level===expected?name+'当前为 '+expected+' 档，请选择新档位。':name+'将从 '+expected+' 档调整为 '+level+' 档。');
   q('doseInfo').textContent=op==='set_detergent'?'自动投放 0–'+max+' 档 · 档位不代表余量':levels.set_detergent?'洗涤剂 · '+q('dose').textContent:''
  }
  const locked=get('lock','childLockState')!==0;
  this.reservation=countdown&&mode!==door&&programs[mode]?.includes(extra)&&remaining<=scheduled&&scheduled<=1440&&compatible&&a.session?
   {mode,extra,delay:remaining,scheduled,session:a.session}:null;
  q('manage').hidden=!countdown;
  const blocked=!this.reservation||!connected||busy||locked||get('alarm','alarm')!==0||remaining<=1;
  q('cancel_schedule').disabled=!supports('cancel_schedule')||blocked;
  q('start_now').disabled=!supports('start_now')||blocked||['doorLockState','automaticDoorState','fanSwitch'].some((k,i)=>get(['door','auto','fan'][i],k)!==0);
  const resumeBlocked=p===3&&(get('door','doorLockState')!==0||get('alarm','alarm')!==0||get('reserved','reservationSwitch')!==0||!(get('auto','automaticDoorState')===0||(mode===door&&get('auto','automaticDoorState')===2)));
  q('logs').disabled=!s||h.connected===false||!compatible;
  this.running=run&&mode>0&&a.session&&compatible?{session:a.session,expected:p,mode}:null;
  const active=connected&&this.running&&!busy&&!locked;
  q('ops').hidden=!run;
  q('pause').hidden=!supports(p===3?'resume':'pause')||(mode===door&&p===2);
  q('pause').disabled=q('pause').hidden||!active||resumeBlocked;
  q('pause').textContent=p===3?'继续运行':'暂停';
  q('stop').disabled=!supports('stop')||!active;
  if(this.held&&(!active||this.held.session!==a.session||this.held.expected!==p||this.held.mode!==mode))this.resetHold();
  q('program').parentElement.parentElement.hidden=q('duration').hidden=q('start').hidden=run||reserved;
  this.options('program',[0,...(compatible?order:[])],{0:'请选择',...names});
  q('program').value=String(this.m);q('program').disabled=!can;
  const opts=programs[this.m]||[0];this.options('extra',opts,{0:'无',...extras});
  q('extra').value=String(this.x);q('extra').disabled=!can||opts.length<2;
  const key=this.m+'/'+this.x;
  const learned=a.cycle_minutes?.[key];
  const typical=Array.isArray(learned)&&learned.length===2&&learned.every(Number.isInteger)&&
    learned[0]>0&&learned[0]<=learned[1]&&learned[1]<1440;
  q('duration').textContent=!this.m?'':cycle[key]?'参考时长 '+cycle[key]+' 分钟':typical?
    '本机参考时长 '+(learned[0]===learned[1]?learned[0]:learned.join('–'))+' 分钟':'以设备为准';
  q('hint').textContent=!connected?'请检查集成连接':busy?'正在读取设备状态…':run?'程序执行期间不能重新启动。':reason||(off?'开机不会发送洗涤程序。':this.m===door?'启动后机门将自动打开。':ready?'选择不会下发，确认启动后才发送。':'请等待设备就绪。');
  if(run&&!busy)q('hint').textContent=locked?'请检查童锁。':resumeBlocked?'请检查机门、报警和预约，暂不能继续。':'长按 1.5 秒结束当前程序并关机，松开可取消。';
  const allowed=supports('schedule')&&!!this.m&&this.m!==door&&ready&&!reserved;
  q('booking').hidden=!allowed;
  q('book').disabled=!allowed||!can;
  const booking=allowed&&q('book').checked;
  q('when').hidden=q('preview').hidden=!booking;
  q('when').disabled=!booking||!can;
  const delta=this.target-ms/1000;
  if(booking&&delta>=60){
   clearTimeout(this.timer);
   const next=(this.target-Math.floor(delta/60)*60)*1000;
   wake(fresh?Math.min(expires,next):next)
  }
  const valid=!!this.target&&delta>=60&&delta<=86400;
  q('preview').textContent=!booking?'':!this.target?'请选择北京时间，已过的时刻按次日计算。':!valid?'时间过近或已过，请重选。':displayTime(this.target)+' 北京时间 · 约 '+Math.floor(delta/60)+' 分钟后启动';
  q('start').textContent=booking?'预约启动':'启动程序';
  if(residual&&!reason)q('hint').textContent='设备已关机，仍保留上次预约字段。开机后请先核对状态。';
  if(reserved&&!busy)q('hint').textContent=!this.reservation?'请刷新状态，或在老板 App 核对预约。':remaining<=1?'即将到点，请在老板 App 核对，避免误停。':blocked?'请检查连接、童锁和报警。':q('start_now').disabled?'立即工作前请检查机门和风机。':'立即工作将跳过等待。结束预约会取消本次预约并关机。';
  const note=!busy&&fresh?a.note:'';
  if(s&&!compatible)q('hint').textContent='面板与集成版本不一致，请刷新页面。';
  q('msg').textContent=this.error||(note==='已启动，程序与回读相符'?'已启动':note)||'';
  q('msg').className=this.error?'warning':'small';
  q('start').disabled=!can||!!reason||!programs[this.m]?.includes(this.x)||!a.session||(booking&&!valid);
  if(this.trial&&bookingLabels[this.trial.operation]){
   if(!this.reservation||q(this.trial.operation).disabled||Object.keys(this.reservation).some(k=>this.trial[k]!==this.reservation[k]))this.cancel()
  }else if(this.trial&&(q('start').disabled||this.trial.mode!==this.m||this.trial.extra!==this.x||this.trial.session!==a.session||
    (this.trial.operation==='schedule')!==booking||(booking&&this.trial.target!==this.target)))this.cancel();
 }
}
if(!customElements.get('w76g2-panel')){
 customElements.define('w76g2-panel-editor',WEditor);
 customElements.define('w76g2-panel',WPanel);
 window.customCards??=[];
 window.customCards.push({type:'w76g2-panel',name:'老板洗碗机',description:'自动匹配 W76A-G2，可选紧凑、标准或详情布局。',preview:true,
  getEntitySuggestion:(_hass,id)=>id===stateId?Object.entries(layouts).map(([layout,[label]])=>({
   label,config:{type:'custom:w76g2-panel',layout}
  })):null
 })
}
})();
