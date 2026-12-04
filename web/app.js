const el=id=>document.getElementById(id),scene=el('scene'),result=el('result');
let cfg={},busy=false;
function add(parent,tag,text,cls){const node=document.createElement(tag);if(text!=null)node.textContent=text;if(cls)node.className=cls;parent.append(node);return node}
function fold(parent,title){const d=add(parent,'details');add(d,'summary',title);return d}
function law(parent,p){const d=fold(parent,'《个人信息保护法》第'+p.article+'条 · '+p.id.split('.').slice(2).join('.'));add(d,'blockquote',p.quote);add(d,'p',p.context,'meta');add(d,'code',p.id);if(p.external_pending)add(d,'p','该款含待解析的外部法规引用。')}
const labels={sender_role:'发送者',receiver_role:'接收者',subject_role:'信息主体',transmitted_attribute:'信息属性',purpose:'目的',consent_form:'同意情况',legal_basis:'场景所述处理依据'};
function report(rows,overview){
 if(!rows.length){add(result,'p','未识别到可核验的处理活动，请补充参与方与具体行为。');return}
 const pending=rows.filter(r=>r.pending);rows=rows.filter(r=>!r.pending);
 const checks=rows.flatMap(r=>r.checks),count=s=>checks.filter(c=>c.status===s).length;
 const head=add(result,'section');add(head,'h2',pending.length?(checks.length?'部分核验完成':'等待进一步核验'):count('未满足')?'存在未满足的义务':count('信息不足')?'仍需补充事实或依据':count('满足')?'已核验的适用事项均满足':'本次候选事项均不适用');
 add(head,'p',overview);
 for(const r of pending){const d=fold(head,r.id+' · 查看待核验内容');d.open=true;add(d,'p',r.pending);add(d,'blockquote',r.source);if(r.provisions.length){add(d,'strong','本地检索候选 · 适用性待确认');for(const p of r.provisions)law(d,p)}}
 const order=['未满足','信息不足','满足','不适用'],counts=add(head,'div',null,'counts');
 for(const status of order){const tile=add(counts,'div',null,'pill');tile.dataset.status=status;add(tile,'span',status);add(tile,'b',String(count(status)))}
 const views=rows.flatMap(r=>r.perspectives||[]);
 if(views.length){add(head,'h3','可能的咨询方与建议');const grid=add(head,'div',null,'viewgrid');
 for(const v of views){const card=add(grid,'article');add(card,'h4',v.role);add(card,'small',v.basis);
 for(const [label,text] of [['风险提示',v.risk],['行动建议',v.action]]){const line=add(card,'p');add(line,'strong',label+'　',label==='风险提示'?'risk-label':'action-label');line.append(text)}
 const d=fold(card,'查看判断依据');add(d,'blockquote',v.evidence);for(const id of v.ids){const p=rows.flatMap(r=>r.provisions).find(p=>p.id===id);if(p)law(d,p)}}}
 for(const [i,status] of order.entries()){if(!count(status))continue;
 const group=fold(result,status+' · '+count(status)+' 项');group.className='group';group.firstChild.dataset.status=status;group.open=i<2;
 for(const r of rows){for(const c of r.checks.filter(c=>c.status===status)){const card=add(group,'article');add(card,'small',r.id+' · '+r.ci.action);add(card,'h3',c.issue,'focus');add(card,'p',c.reason);
 const evidence=fold(card,'场景原句与法条依据');for(const q of c.facts)add(evidence,'blockquote',q);
 for(const id of c.ids)law(evidence,r.provisions.find(p=>p.id===id));
 if(c.question){const line=add(card,'p');add(line,'strong','待补充　');line.append(c.question)}}}}
 for(const r of rows){const a=add(result,'article');add(a,'strong',r.id+' · '+r.ci.action);
 const d=fold(a,'查看 CI 转化');for(const [k,name] of Object.entries(labels)){const x=r.ci[k];
 const v=x.roles? (x.entity||'未说明')+' → '+(x.roles.map(i=>cfg.roles[i]).join(' / ')||'未定')+'（'+x.state+'）':x.value||'未说明';
 add(d,'p',name+'：'+v);if(x.quote)add(d,'small','原句：'+x.quote)}
 for (const [k,name] of [['sender_is_subject','发送者是信息主体'],['receiver_is_subject','接收者是信息主体']]) add(d,'p',name+'：'+(r.ci[k]===null?'未说明':r.ci[k]?'是':'否'));
 }
 const b=add(result,'button','补充或修正场景');b.onclick=()=>{scene.focus();scene.setSelectionRange(scene.value.length,scene.value.length)}
}
function controls(){el('judge').disabled=busy||!cfg.ready;el('search').disabled=busy;el('example').disabled=busy;scene.readOnly=busy;el("avatar").disabled=busy}
async function run(mode){if(!scene.value.trim()){scene.focus();return}busy=true;controls();result.replaceChildren();result.classList.remove('arrive');result.setAttribute('aria-busy','true');
 const started=performance.now(),search=mode==='search';
 const tick=()=>{const sec=Math.floor((performance.now()-started)/1000);el('status').textContent=(search?'正在本地检索':'正在提取 CI、检索法规并逐项核验')+' · 已等待 '+sec+' 秒 · '+(search?'预计约 1 秒':'预计 30–120 秒，多活动场景可能更久')};
 const runId=mode==='analyze'?crypto.randomUUID().replaceAll('-',''):null;
 if(runId){el('judgments').textContent='正在识别活动，随后显示判断总数。';el('timings').replaceChildren()}
 tick();const timer=setInterval(tick,1000);const poll=mode==='analyze'?setInterval(()=>loadStats(null,runId),2000):null;
 for(const widths of [[44,90,70],[30,96,82,61]]){const card=add(result,'section');card.setAttribute('aria-hidden','true');for(const width of widths)add(card,'div',null,'sk').style.width=width+'%'}
 try{const resp=await fetch('/api/'+mode,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({scenario:scene.value,run_id:runId})});const data=await resp.json();if(!resp.ok)throw Error(data.error||'请求失败');
 result.replaceChildren();result.classList.add('arrive');if(mode==='search'){el('heading').textContent='法条检索';const s=add(result,'section');add(s,'h2','候选法规 · 按法规树相关度排序');data.result.forEach(p=>law(s,p));if(!data.result.length)add(s,'p','未找到匹配条文。')}else {selected=data.id;el('heading').textContent=data.title;report(data.result,data.overview);await refreshRecords()}
 el('status').textContent=mode==='search'?'本地检索完成。':data.result.some(r=>r.pending)?'已保存报告，部分内容待核验。':'已完成本次核验。';
 }catch(e){result.replaceChildren();el('status').textContent=e.message}finally{clearInterval(timer);clearInterval(poll);loadStats(null,runId);result.removeAttribute('aria-busy');busy=false;controls()}}
el('judge').onclick=()=>run('analyze');el('search').onclick=()=>run('search');
el('example').onclick=()=>{scene.value='商城向乙公司提供会员手机号。乙公司自行决定营销目的和处理方式。商城以个人同意作为此次提供的依据，会员只勾选了通用隐私政策，没有就此次提供作出单独同意。';result.replaceChildren();el('status').textContent=''};
scene.oninput=()=>{if(result.children.length){result.replaceChildren();el('status').textContent='场景已更新，请重新运行。'}};
controls();fetch('/api/config').then(r=>r.json()).then(x=>{cfg=x;setupStats(x);el('identity').textContent=x.username||'访客';el('avatar').textContent=x.username?Array.from(x.username)[0]:'访';setPhoto(x.avatar);initHistory().catch(e=>el('status').textContent=e.message);el('config').textContent=x.ready?'分析时将场景发送至 '+x.provider+'（'+x.model+'）。本地检索仅使用本机数据。':(x.error||'请在 config.json 的 api_key 中填写 DeepSeek 密钥，保存后刷新页面。本地检索已就绪。');controls()}).catch(()=>el('status').textContent='无法连接本地服务。')

document.addEventListener('pointerdown',e=>{
 const b=e.target.closest('button');if(!b||b.disabled)return;
 const box=b.getBoundingClientRect(),w=add(b,'span',null,'wave');
 Object.assign(w.style,{left:(e.clientX-box.left)+'px',top:(e.clientY-box.top)+'px',width:box.width*2.4+'px',height:box.width*2.4+'px'});
 w.onanimationend=()=>w.remove()
});
async function api(path,body){
 const r=await fetch('/api/'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
 const data=await r.json();if(!r.ok)throw Error(data.error||'操作失败');return data
}
function demo(){
 el('heading').textContent='示例咨询 · 会员手机号用于营销';result.replaceChildren();
 add(result,'blockquote','商城以个人同意为依据，将会员手机号提供给自行决定营销目的和方式的乙公司。会员只接受了通用隐私政策，明确未就此次提供单独同意。');
 add(result,'h2','未满足 · 单独同意');add(result,'p','按示例事实，乙公司属于其他个人信息处理者。商城此次提供手机号欠缺第23条要求的单独同意。');
 const d=fold(result,'查看 CI 转化');add(d,'p','发送者：商城　接收者：乙公司　信息主体：会员　信息属性：手机号　目的：营销　同意：明确未单独同意');
 const l=fold(result,'《个人信息保护法》第23条');add(l,'blockquote','并取得个人的单独同意。')
}
let selected=null;
async function openRecord(id){const r=await api('records/'+id);selected=id;scene.value=r.scene;el('heading').textContent=r.title;result.replaceChildren();report(r.result,r.overview);await loadStats(id)}
async function refreshRecords(){
 const rows=await api('records'),list=el('records');list.replaceChildren();
 if(!rows.length)add(list,'small','尚无已保存的咨询');
 for(const r of rows){const line=add(list,'div',null,'record');
 const action=(label,fn)=>{add(line,'button',label).onclick=async()=>{if(busy)return;try{await fn()}catch(e){el('status').textContent=e.message}}};
 action(r.title,()=>openRecord(r.id));
 action('改名',async()=>{const title=prompt('咨询标题',r.title);if(title===null)return;await api('rename',{id:r.id,title});if(selected===r.id)el('heading').textContent=title.trim();await refreshRecords()});
 action('删除',async()=>{if(!confirm('删除这条咨询记录？'))return;await api('delete',{id:r.id});if(selected===r.id){selected=null;scene.value='';demo()}await refreshRecords()})}
 return rows
}
async function initHistory(){const rows=await refreshRecords();if(rows.length)await openRecord(rows[0].id);else demo()}

const dialog=el('account');
el('avatar').onclick=()=>{el('photo').hidden=!cfg.username;el('credentials').hidden=!!cfg.username;el('logout').hidden=!cfg.username;el('accountTitle').textContent=cfg.username||'个人账户';el('accountMsg').textContent='';dialog.showModal()};
el('closeAccount').onclick=()=>dialog.close();
dialog.onclose=()=>el('pwd').value='';
el('credentials').onsubmit=async e=>{e.preventDefault();const buttons=dialog.querySelectorAll('form button');buttons.forEach(b=>b.disabled=true);try{await api(e.submitter?.value||'login',{name:el('username').value,password:el('pwd').value});location.reload()}catch(err){el('accountMsg').textContent=err.message}finally{buttons.forEach(b=>b.disabled=false)}};
el('logout').onclick=async()=>{try{await api('logout',{});location.reload()}catch(err){el('accountMsg').textContent=err.message}};

function setPhoto(data){if(data){const img=document.createElement('img');img.alt='账户头像';img.className='profile-pic';img.src='data:image/png;base64,'+data;el('avatar').replaceChildren(img)}}
el('photoFile').onchange=async e=>{
 try{const file=e.target.files[0];if(!file)return;if(file.size>8*1024*1024)throw Error('请选择 8 MB 以内的图片');
 const bmp=await createImageBitmap(file),canvas=document.createElement('canvas');canvas.width=canvas.height=96;
 const side=Math.min(bmp.width,bmp.height);canvas.getContext('2d').drawImage(bmp,(bmp.width-side)/2,(bmp.height-side)/2,side,side,0,0,96,96);bmp.close();
 const image=canvas.toDataURL('image/png').split(',')[1];await api('avatar',{image});setPhoto(image);el('accountMsg').textContent='头像已保存。'
 }catch(err){el('accountMsg').textContent=err.message}finally{e.target.value=''}
};
let statsSequence=0;
function setupStats(x){for(const m of new Set([x.model,...x.models].filter(Boolean))){const o=add(el('models'),'option',m);o.value=m}el('models').value=x.model;loadStats()}
el('models').onchange=async e=>{const model=e.target.value;try{await api('model',{model});cfg.model=model;if(cfg.ready)el('config').textContent='分析时将场景发送至 '+cfg.provider+'（'+model+'）。本地检索仅使用本机数据。'}catch(err){e.target.value=cfg.model;el('status').textContent=err.message}};
function metric(title,i,o,format){
 const box=add(el('metrics'),'div',null,'metric');add(box,'small',title);add(box,'strong',format(i+o));
 const bar=add(box,'div',null,'bar');for(const [tag,value] of [['i',i],['b',o]])add(bar,tag).style.width=(i+o?100*value/(i+o):0)+'%';
 add(box,'small','输入 '+format(i)+' · 输出 '+format(o))
}
function progress(tasks,retries){
 const box=el('judgments');
 if(!tasks.length){box.replaceChildren();return}
 if(!box.querySelector('.judgment-head')){
   box.replaceChildren();
   const head=add(box,'div',null,'judgment-head');add(head,'strong','判断进度');add(head,'span');
   const track=add(box,'div',null,'judgment-track');track.setAttribute('role','progressbar');track.setAttribute('aria-label','判断进度');track.setAttribute('aria-valuemin','0');add(track,'div',null,'judgment-fill');
   add(box,'p',null,'judgment-retry');const details=fold(box,'各项判断进度');add(details,'div')
 }
 const ended=tasks.filter(t=>['完成','部分完成','失败待核验'].includes(t.state)).length;
 const failed=tasks.filter(t=>t.state==='失败待核验').length,done=ended===tasks.length;
 const state=(done?'✓ 已结束':'判断中')+' · '+ended+' / '+tasks.length+' 项'+(done&&failed?' · '+failed+' 项失败':'');
 box.querySelector('.judgment-head span').textContent=state;
 const track=box.querySelector('.judgment-track');track.setAttribute('aria-valuemax',tasks.length);track.setAttribute('aria-valuenow',ended);track.setAttribute('aria-valuetext',state);track.firstChild.style.width=(100*ended/tasks.length)+'%';
 const note=box.querySelector('.judgment-retry');note.hidden=!retries;note.textContent=(tasks.some(t=>t.state==='校验重试')?'正在重试 · ':'')+'已重试 '+retries+' 次';
 const list=box.querySelector('details div');list.replaceChildren();for(const t of tasks)add(list,'div','A'+t.activity+' · '+t.action+'　'+t.state)
}
async function loadStats(record,runId){const seq=++statsSequence;try{
 const data=await api('stats'+(record?'?record='+encodeURIComponent(record):runId?'?run='+encodeURIComponent(runId):''));if(seq!==statsSequence)return;
 const t=data.totals;el('metrics').replaceChildren();metric('累计 Token',t.i,t.o,n=>n.toLocaleString());metric('累计估算费用',t.ci,t.co,n=>'¥'+n.toFixed(5));
 el('meterNote').textContent='自启用计量起统计。按输入缓存和分时单价估算，实际以账单为准。'+(t.missing?' 有 '+t.missing+' 次调用缺少用量或定价。':'');
 progress(data.tasks||[],data.retries||0);const table=el('timings');table.replaceChildren();const r=data.trace;el('timingTitle').textContent=record?'所选咨询耗时':'最近咨询耗时';
 if(!r){add(add(table,'tr'),'td','暂无该次咨询的耗时数据');return}
 const header=add(table,'tr');for(const h of ['阶段','次数','累计耗时'])add(header,'th',h);
 let sum=0;for(const row of data.stages){const tr=add(table,'tr');sum+=row.seconds;for(const v of [row.stage,row.calls,row.seconds.toFixed(2)+' s'])add(tr,'td',v)}
 if(r.state==='进行中'&&r.active){const tr=add(table,'tr');for(const v of [r.active+' · 进行中','—',Math.max(0,Date.now()/1000-r.since).toFixed(0)+' s'])add(tr,'td',v)}
 if(r.state!=='进行中'&&!data.tasks?.length){const tr=add(table,'tr');for(const v of ['校验、保存等','—',Math.max(0,r.total-sum).toFixed(2)+' s'])add(tr,'td',v)}
 const tr=add(table,'tr');for(const v of [r.state+' · 实际历时',r.model,r.state==='进行中'?'计时中':r.total.toFixed(2)+' s'])add(tr,'td',v)
 }catch(err){if(seq===statsSequence)el('meterNote').textContent='统计暂不可用：'+err.message}}
