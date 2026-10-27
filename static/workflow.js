'use strict';
let workflowKey='', workflowData=null;
const paneState=new Map(), pageStarted=Date.now()/1000;
function button(text,action,cls='secondary'){const b=node('button',text,cls);b.type='button';b.addEventListener('click',async()=>{b.disabled=true;try{await action();}catch(e){notice(e.message);}finally{b.disabled=false;}});return b;}
function remembered(details,key){details.open=paneState.get(key)||false;details.addEventListener('toggle',()=>paneState.set(key,details.open));return details;}
function modelName(id){
  if(!id)return 'CLI 기본값';
  const match=id.match(/^claude-(fable|opus|sonnet|haiku)-(\d+)(?:-(\d+))?(.*)$/i);
  if(match)return match[1][0].toUpperCase()+match[1].slice(1)+' '+match[2]+(match[3]?'.'+match[3]:'')+match[4];
  return id.replace(/^gpt-/i,'GPT-').replace(/-(astra|sol|terra|luna)$/i,(_,name)=>' '+name[0].toUpperCase()+name.slice(1));
}
function modelState(job,events,actor){
  let configured=job.execution?.[actor]?.model||'',observed='',effort=job.execution?.[actor]?.effort||'';
  for(const e of events){
    if(e.actor!==actor||e.subagent_id)continue;
    if(e.kind==='execution'){configured=e.model||'';effort=e.effort||effort;observed='';}
    else if(['session','message','review'].includes(e.kind)){
      const models=[e.model,...(Array.isArray(e.observed_models)?e.observed_models:[])].filter(x=>typeof x==='string'&&x);
      if(models.length)observed=models.at(-1);
    }
  }
  return {configured,observed,effort,label:modelName(observed||configured),source:observed?'실행 확인':configured?'설정 모델 · 실행 미확인':'실행 모델 미확인'};
}
function modelAvatar(actor){
  const avatar=node('span',undefined,'model-avatar '+actor);avatar.setAttribute('aria-hidden','true');
  if(['claude','codex'].includes(actor))avatar.classList.add('app-icon');
  else avatar.textContent=actor==='user'?'나':'↔';
  return avatar;
}
function renderParticipants(job,events){
  const target=$('model-profiles'),last=events.filter(e=>e.kind==='execution'&&!e.subagent_id).at(-1);
  const active=['running','waiting','stopping'].includes(job.status)?last?.actor:null;
  const signature=JSON.stringify([job.status,job.phase,job.lead,job.review,...['claude','codex'].map(a=>modelState(job,events,a)),active]);
  if(target.dataset.signature===signature)return;target.dataset.signature=signature;target.replaceChildren();
  for(const actor of ['claude','codex']){
    const model=modelState(job,events,actor),card=node('div',undefined,'model-profile'),info=node('div'),heading=node('div',undefined,'profile-heading');
    heading.append(node('strong',names[actor]),node('span',job.execution?.tier==='orchestrated'?(actor===job.lead?'작업 지휘':'독립 검토 지휘'):(actor===job.lead?'주 담당':'독립 검토'),'profile-role'));
    const label=node('div',model.label,'profile-model');label.title=model.observed||model.configured||'CLI에서 선택한 모델명이 아직 보고되지 않았습니다.';
    info.append(heading,label,node('small',model.source+(model.effort?' · '+model.effort:''),'profile-evidence'));
    const working=active===actor;card.dataset.active=String(working);card.dataset.running=String(working&&job.status==='running');
    const status=working?(job.status==='waiting'?'답변 대기':job.status==='stopping'?'중단 중':phaseNames[job.phase]||'작업 중'):['completed','blocked','failed','interrupted'].includes(job.status)?'작업 종료':'대기';
    card.append(modelAvatar(actor),info,node('span',status,'profile-status'));target.append(card);
  }
}
function compactTimeline(events){
  const target=$('timeline'),job=state.detail.job,signature=JSON.stringify([state.selected,events[0]?.id,events.at(-1)?.id,events.length,job.status,job.phase]);
  if(target.dataset.signature===signature)return;target.dataset.signature=signature;target.replaceChildren();
  const heading=node('div',undefined,'chat-heading');heading.append(node('h2','함께 진행하는 작업'),node('p','무엇을 확인했고, 무엇을 고쳐야 하는지 읽어보세요.','quiet'));target.append(heading);if(state.detail.has_older)target.append(button('이전 기록 더 보기',loadOlder));
  function bubble(actor,model,time,content,key){
    const row=node('article',undefined,'chat-row '+actor),body=node('div',undefined,'chat-bubble'),meta=node('div',undefined,'chat-meta');
    meta.append(node('strong',names[actor]|| (actor==='user'?'나':'Workbench')));
    if(model){const label=node('span',model.label+' · '+model.source);label.title=model.observed||model.configured||'';meta.append(label);}
    if(time){const stamp=node('time',new Date(time*1000).toLocaleTimeString('ko-KR',{hour:'2-digit',minute:'2-digit'}));stamp.dateTime=new Date(time*1000).toISOString();meta.append(stamp);}
    body.append(meta);
    if(typeof content==='string'&&content.length>1600){
      const preview=markdown(content),tail=node('div',undefined,'report'),fold=remembered(node('details',undefined,'chat-long'),key);
      // Split rendered nodes so code, lists and inline formatting survive the fold without repeating text.
      const walker=document.createTreeWalker(preview,NodeFilter.SHOW_TEXT),range=document.createRange();
      let remaining=1000,text;
      while((text=walker.nextNode())){if(text.length>remaining)break;remaining-=text.length;}
      if(text){
        range.setStart(text,remaining);range.setEnd(preview,preview.childNodes.length);tail.append(range.extractContents());
        const summary=node('summary',fold.open?'접기':'전체 내용 읽기');
        fold.append(summary,tail);fold.addEventListener('toggle',()=>{summary.textContent=fold.open?'접기':'전체 내용 읽기';});
        body.append(preview,fold);
      }else body.append(preview);
    }else body.append(typeof content==='string'?markdown(content):content);
    row.append(modelAvatar(actor),body);return row;
  }
  target.append(bubble('user',null,job.created,job.request,state.selected+':request'));
  const seen=[],groups=[],internal=[];
  for(const e of events){
    seen.push(e);
    if(['status','result','usage','environment','rate_limit','context'].includes(e.kind))continue;
    const actor=e.actor||'host';let model=['claude','codex'].includes(actor)?modelState(job,e.subagent_id?seen.filter(x=>x.subagent_id===e.subagent_id).map(({subagent_id,...x})=>x):seen,actor):null;
    if(model&&!model.observed&&e.kind==='review'){
      const started=seen.filter(x=>x.actor===actor&&x.kind==='execution').at(-1)?.at||job.created;
      const evidence=events.filter(x=>x.actor===actor&&x.model_source==='codex turn_context'&&x.observed_at>=started&&x.observed_at<=e.at).sort((a,b)=>a.observed_at-b.observed_at).at(-1);
      if(evidence)model=modelState(job,[...seen,evidence],actor);
    }
    const conversational=['message','review','failure','subagent'].includes(e.kind);
    if(!conversational){internal.push(e);continue;}
    groups.push({actor,model,event:e});
  }
  function render(g){
    const e=g.event;if(e.kind==='review'){const body=node('div');body.append(node('span',({APPROVED:'검토 통과',REVISE:'수정이 필요합니다',BLOCKED:'확인이 필요합니다'}[e.review.verdict]||e.review.verdict),'verdict'),markdown(e.review.summary||''));for(const f of e.review.findings||[]){const finding=node('section',undefined,'chat-finding');finding.append(node('h3',f.title||f.id||'검토 의견'),markdown(f.evidence||f.message||''),node('strong','수정 제안'),markdown(f.fix||f.suggested_fix||''));body.append(finding);}return bubble(g.actor,g.model,e.at,body);}
    if(e.kind==='subagent'&&e.state==='started'&&e.model)g.model={configured:e.model,observed:'',effort:e.effort,label:modelName(e.model),source:'배정 모델 · '+(e.effort||'기본 추론')};
    if(e.kind==='subagent')return bubble(g.actor,g.model,e.at,(e.state==='started'&&e.assigned_by?`${names[e.assigned_by]||e.assigned_by} 지휘자가 배정`:({started:'맡은 작업',completed:'분담 작업 결과',failed:'분담 작업 확인 필요'}[e.state]||'분담 작업'))+(e.reason?' · '+e.reason:'')+'\n\n'+(e.text||''),state.selected+':subagent:'+e.id);
    return bubble(g.actor,g.model,e.at,e.text||e.message||e.error||'',state.selected+':message:'+e.id);
  }
  function appendConversation(container,items){
    let previous;
    for(const g of items){
      const row=render(g),worker=JSON.stringify([g.actor,g.event.subagent_id||null,g.model?.observed||g.model?.configured||null]);
      row.setAttribute('aria-label',(names[g.actor]||'Workbench')+' 답변');
      if(['claude','codex'].includes(g.actor)&&worker===previous){
        row.classList.add('continuation');row.querySelector('.model-avatar').remove();row.querySelector('.chat-meta').remove();
      }
      container.append(row);previous=worker;
    }
  }
  if(groups.length>30){const older=remembered(node('details',undefined,'chat-older'),state.selected+':older');older.append(node('summary',`이전 대화 ${groups.length-30}개`));let built=false;const fill=()=>{if(!older.open||built)return;built=true;appendConversation(older,groups.slice(0,-30));};older.addEventListener('toggle',fill);fill();target.append(older);}
  appendConversation(target,groups.slice(-30));
  if(!groups.length)target.append(node('p','아직 전달된 설명이 없습니다. 작업 중에는 대화 아래에서 현재 워커를 확인할 수 있습니다.','quiet'));
  const status=node('p',statusNames[job.status]+' · '+(phaseNames[job.phase]||job.phase),'chat-status');status.setAttribute('role','status');target.append(status);
  if(internal.length){const raw=remembered(node('details',undefined,'chat-older'),state.selected+':internal');raw.append(node('summary','내부 실행 기록 · 문제 진단용'));let built=false;const fill=()=>{if(!raw.open||built)return;built=true;for(const e of internal)raw.append(detailBox((names[e.actor]||'Workbench')+' · '+(e.name||e.kind),e.input??e.content??e.item??e.event??e));};raw.addEventListener('toggle',fill);fill();target.append(raw);}
  const worker=events.filter(e=>e.kind==='execution'&&!e.subagent_id).at(-1)?.actor;
  if(job.status==='running'&&['claude','codex'].includes(worker)){
    const activity=node('div',undefined,'worker-activity '+worker);activity.dataset.running='true';activity.setAttribute('role','status');
    activity.append(modelAvatar(worker),node('span',names[worker]+' · 작업중…'));target.append(activity);
  }
}
async function refreshWorkflow(force=false){
  if(!state.detail)return;const job=state.detail.job,jid=job.id,key=JSON.stringify([jid,job.updated,job.limits,job.decisions,state.detail.events.filter(e=>['review','decision','restore','usage','status','execution','context','compaction'].includes(e.kind)).at(-1)?.id,state.jobs.filter(j=>j.parent_id===jid)]);
  if(!force&&key===workflowKey)return;workflowKey=key;
  try{const d=await api(`/api/jobs/${jid}/workflow`);if(state.selected!==jid||workflowKey!==key)return;workflowData=d;renderFlow(d);renderDecisions(d);renderUsage(d.usage);}catch(e){workflowKey='';notice(e.message);}
}
function renderFlow(data){const target=$('workflow-summary');target.replaceChildren();target.append(node('h2','작업 흐름'));if(data.parent)target.append(button('이전 작업으로',()=>selectJob(data.parent)),button('이전 결과와 비교',()=>compareResults(state.selected,data.parent)));
  for(const child of data.children){target.append(button('결과 비교',()=>compareResults(state.selected,child.id)),button(`${{fix:'수정',supplement:'보완 검토',recheck:'재검수',science:'Science → Claude 종합 → Codex 검토'}[child.kind]||'후속'} · ${statusNames[child.status]} · ${child.title}`,()=>selectJob(child.id),'flow-link'));}
  if(!data.parent&&!data.children.length)target.append(node('p','후속 검토·수정·재검수를 원 작업과 연결합니다.','quiet'));
  const actions=node('div',undefined,'workflow-actions');for(const [kind,label] of [['fix','수용한 지적 반영'],['supplement','보완 검토'],['recheck','독립 재검수']])actions.append(button(label,()=>openFollowup(kind)));
  actions.append(button('Claude Science 연결',openScience));target.append(actions,node('p','후속 작업의 완료가 원 검토의 승인을 뜻하지 않습니다. 각 판정과 확인 범위를 따로 보존합니다.','quiet'));
}
function renderDecisions(data){const target=$('finding-decisions');if(!target)return;target.replaceChildren();target.append(node('h2','지적별 처리'));
  if(!data.findings.length){target.append(node('p','구조화된 검토 지적이 아직 없습니다. 별도 보고서는 보완 검토로 연결할 수 있습니다.','quiet'));return;}
  const latest=state.detail.events.filter(e=>e.kind==='review').at(-1)?.id;const older=remembered(node('details',undefined,'event-group'),state.selected+':old-findings');older.append(node('summary',`이전 검토 지적 ${data.findings.filter(f=>f.review_id!==latest).length}개 보기`));
  for(const row of data.findings){const f=row.finding,d=remembered(node('details',undefined,'finding-item'),state.selected+':finding:'+row.key);d.append(node('summary',`${row.review_id===latest?'최신':'이전'} · ${f.id||row.key} · ${f.severity||''} · ${f.path||f.title||''} · ${{pending:'미처리',accept:'수용',reject:'기각',defer:'보류'}[row.decision]}`));
    d.append(markdown(f.evidence||f.message||''),markdown(f.fix||f.suggested_fix||''));
    const draft=state.drafts['finding:'+row.key]||{decision:row.decision,reason:row.reason};const sel=node('select');sel.setAttribute('aria-label','지적 처분');for(const [v,t] of [['pending','미처리'],['accept','수용'],['reject','기각'],['defer','보류']])sel.append(new Option(t,v));sel.value=draft.decision;
    const reason=node('textarea');reason.rows=2;reason.placeholder='수용·기각·보류 근거';reason.setAttribute('aria-label','처분 근거');reason.value=draft.reason;
    const cache=()=>{state.drafts['finding:'+row.key]={decision:sel.value,reason:reason.value};};sel.addEventListener('change',cache);reason.addEventListener('input',cache);
    d.append(sel,reason,button('처분 저장',async()=>{await api(`/api/jobs/${state.selected}/decision`,{key:row.key,decision:sel.value,reason:reason.value});delete state.drafts['finding:'+row.key];saveDrafts();await refreshWorkflow(true);}));
    const children=data.children.filter(c=>(c.accepted_findings||[]).includes(row.key));for(const c of children)d.append(button(`연결된 수정 · ${statusNames[c.status]}`,()=>selectJob(c.id),'text-button'));
    d.append(node('p','수용은 수정 완료·검수 통과 표시가 아닙니다. 연결된 작업의 결과·변경·판정을 확인하세요.','quiet'));(row.review_id===latest?target:older).append(d);
  }
  if(older.children.length>1)target.append(older);
}
function openFollowup(purpose){const j=state.detail.job;$('followup-purpose').value=purpose;$('followup-request').value='';$('followup-edit').checked=false;$('followup-edit-row').hidden=purpose!=='fix';$('followup-error').textContent='';
  const scope=$('followup-scope');scope.replaceChildren(node('p','대상 폴더: '+j.project));
  if(purpose==='fix'){const accepted=workflowData.findings.filter(f=>f.decision==='accept');scope.append(node('p',`수용 지적 ${accepted.length}개만 반영합니다. 새 작업에서 현재 파일을 확인하고 독립 최종 검토를 수행합니다.`));for(const r of accepted)scope.append(node('p',`${r.finding.id||r.key} · ${r.finding.path||''} · ${r.finding.fix||r.finding.evidence||''}`));}
  else scope.append(node('p','원본 편집 없이 현재 자료와 이전 결과를 읽는 후속 작업입니다.'));
  $('followup-required').value=(j.required_files||[]).join('\n');$('followup-dialog').showModal();
}
function renderContext(target,ctx){
  const k=n=>Math.round(n/1000)+'k',parts=[];
  for(const p of ['codex','claude']){const c=ctx[p]?.context;if(c)parts.push(`${names[p]} ${c.estimated?'약 ':''}${c.pct}% (${k(c.used)}/${k(c.window)})${c.estimated?' · 추정':''}`);}
  target.append(node('p',parts.length?'컨텍스트 '+parts.join(' · '):'컨텍스트 보고 없음 · 0으로 추정하지 않습니다.',parts.length?undefined:'quiet'));
  for(const p of ['codex','claude']){const c=ctx[p]?.compaction;if(!c)continue;
    const how=c.reason==='threshold'?' (자동 · 80% 이상)':c.reason==='manual'?' (수동)':'';
    target.append(node('p',`${names[p]} 압축 ${({started:'시작됨',completed:'완료',failed:'실패'})[c.status]||c.status}${how} · ${new Date(c.at*1000).toLocaleString()}${c.error?' · '+c.error:''}`,c.status==='failed'?'form-error':'quiet'));}
}
function renderUsage(u){const target=$('usage-panel');target.replaceChildren();target.append(node('p',state.detail.job.stage_calls===undefined?'이전 작업 · 시간과 단계 횟수 미집계':`실행 ${Math.round(u.active_seconds/60)}분 · 단계 시작 ${u.calls}회`));target.append(node('p',`관찰된 세션 시작 ${u.observed_calls??u.calls}회 · 하위 작업 ${u.subagents?.started??0}회 (완료 ${u.subagents?.completed??0} · 실패 ${u.subagents?.failed??0})`));renderContext(target,u.context||{});const controls=node('div',undefined,'limit-grid');
  const draftKey='limits:'+state.selected,draft=state.drafts[draftKey]||u.limits;const values={};for(const [key,label,max] of [['minutes','실행 시간 한도(분)',1440],['calls','단계 시작 한도(회)',100]]){const wrap=node('label',label),input=node('input');input.type='number';input.min=0;input.max=max;input.value=draft[key]??0;values[key]=input;input.addEventListener('input',()=>{state.drafts[draftKey]={minutes:values.minutes.value,calls:values.calls.value};});wrap.append(input);controls.append(wrap);}
  controls.append(button('한도 저장',async()=>{await api(`/api/jobs/${state.selected}/limits`,{minutes:Number(values.minutes.value),calls:Number(values.calls.value)});delete state.drafts[draftKey];saveDrafts();await refreshWorkflow(true);}));target.append(controls,node('p','0은 제한 없음입니다. 한도는 작업별 누적값이며 재개해도 초기화하지 않습니다.','quiet'),node('p',u.note,'quiet'));
  const records=remembered(node('details'),state.selected+':usage');records.append(node('summary',`제공자 사용량 기록 ${u.records.length}개`));let built=false;const fill=()=>{if(!records.open||built)return;built=true;for(const r of u.records)records.append(detailBox((names[r.actor]||r.actor)+' · '+new Date(r.at*1000).toLocaleString(),r.usage));};records.addEventListener('toggle',fill);fill();target.append(records);if(!u.records.length)target.append(node('p','제공자가 보고한 사용량이 없습니다. 0으로 추정하지 않습니다.','quiet'));
}
async function loadChanges(){const jid=state.selected,d=await api(`/api/jobs/${jid}/changes`);if(jid!==state.selected)return;const t=$('changes-list');t.replaceChildren(node('p',d.attribution,'quiet'));for(const f of d.files){const wrap=node('details');wrap.append(node('summary',`${f.path} · ${f.backup?'이전 텍스트 백업 있음':'이전 백업 없음'}`));let loaded=false;wrap.addEventListener('toggle',async()=>{if(!wrap.open||loaded)return;loaded=true;try{const v=await api(`/api/jobs/${jid}/changes?path=${encodeURIComponent(f.path)}`);wrap.append(node('pre',v.diff,'diff-view'));if(v.truncated)wrap.append(node('p','비교가 길어 일부만 표시합니다.','quiet'));if(v.conflict)wrap.append(node('p','작업 이후 변경됨 — 자동 복원할 수 없습니다.','form-error'));if(v.restorable)wrap.append(button('이 파일을 이전 백업으로 복원',async()=>{if(!confirm(`${f.path}\n표시된 작업 후 버전과 현재 파일이 같은 경우에만 이전 백업으로 복원합니다. 현재 내용도 별도 보관합니다. 계속할까요?`))return;await api(`/api/jobs/${jid}/restore`,{path:f.path,expected:v.expected});await refresh();await loadChanges();}));}catch(e){wrap.append(node('p',e.message,'form-error'));}});t.append(wrap);}if(!d.files.length)t.append(node('p','기록된 변경이 없습니다. 실행 전·중단 작업은 사본이 아직 없을 수 있습니다.','quiet'));t.append(detailBox('백업·관찰 범위의 한계',d.limitations));}
async function loadEvidence(){const jid=state.selected,t=$('evidence-list');t.replaceChildren(node('p','현재 파일 버전을 확인하는 중…','quiet'));const d=await api(`/api/jobs/${jid}/evidence`);if(jid!==state.selected)return;t.replaceChildren(node('p',d.stale?'근거 파일이 변경되었거나 접근할 수 없습니다. 이전 판정을 현재 자료에 적용하지 마세요.':'기준에 포함된 파일의 현재 해시를 확인했습니다. 완독·전체 근거 확보를 뜻하지 않습니다.',d.stale?'form-error':'quiet'),node('p',d.note,'quiet'));
  for(const status of ['changed','unreadable','unchanged']){const items=d.files.filter(f=>f.status===status),box=node('details');box.append(node('summary',`${{changed:'변경됨',unreadable:'접근 불가',unchanged:'버전 일치'}[status]} ${items.length}개`));let built=false;box.addEventListener('toggle',()=>{if(box.open&&!built){built=true;for(const f of items)box.append(detailBox(f.path,{기준해시:f.sha256,현재해시:f.current,열람범위:f.coverage}));}});t.append(box);}
  t.append(detailBox('접근 점검 기록 · 부분 읽기와 실패',d.preflight),detailBox('기준에서 제외된 범위',d.limitations));
}
function handleNotification(e){if(!localStorage.getItem('claudex-notifications')||e.at<pageStarted||!('Notification'in window)||Notification.permission!=='granted')return;const terminal=e.kind==='status'&&['completed','failed','blocked','interrupted'].includes(e.status);if(e.kind!=='question'&&!terminal)return;const key='claudex-notified-'+e.id;if(sessionStorage.getItem(key))return;sessionStorage.setItem(key,'1');const n=new Notification('Claudex · '+(e.kind==='question'?'답변이 필요합니다':statusNames[e.status]),{body:'작업실에서 결과와 필요한 조치를 확인하세요.',tag:'claudex-'+e.job});n.onclick=()=>{window.focus();selectJob(e.job);n.close();};}
function renderNotificationToggle(){
  const control=$('notifications'),supported='Notification'in window;
  const enabled=supported&&Notification.permission==='granted'&&!!localStorage.getItem('claudex-notifications');
  const blocked=supported&&Notification.permission==='denied';
  control.setAttribute('aria-pressed',String(enabled));
  control.setAttribute('aria-label',enabled?'알림 끄기':blocked?'알림 차단됨 · 설정 안내':'알림 켜기');
  control.title=!supported?'이 브라우저는 시스템 알림을 지원하지 않습니다.':blocked?'알림 차단됨 · 브라우저 설정에서 허용하세요.':enabled?'알림 켜짐 · 클릭하여 끄기':'알림 꺼짐 · 클릭하여 켜기';
}
$('notifications').addEventListener('click',async()=>{
  const control=$('notifications');
  if(!('Notification'in window)){notice('이 브라우저는 시스템 알림을 지원하지 않습니다.');return;}
  if(Notification.permission==='denied'){renderNotificationToggle();notice('알림이 차단되어 있습니다. 브라우저 설정에서 알림을 허용하세요.');return;}
  if(localStorage.getItem('claudex-notifications')&&Notification.permission==='granted'){localStorage.removeItem('claudex-notifications');renderNotificationToggle();return;}
  control.disabled=true;
  try{const permission=await Notification.requestPermission();if(permission==='granted')localStorage.setItem('claudex-notifications','1');else notice('알림 권한이 허용되지 않았습니다. 브라우저 설정에서 변경할 수 있습니다.');}
  catch(error){notice(error.message);}
  finally{control.disabled=false;renderNotificationToggle();}
});
window.addEventListener('focus',renderNotificationToggle);
window.addEventListener('storage',event=>{if(event.key==='claudex-notifications'||event.key===null)renderNotificationToggle();});
renderNotificationToggle();
$('close-followup').addEventListener('click',()=>$('followup-dialog').close());
$('followup-form').addEventListener('submit',async e=>{e.preventDefault();const submit=$('submit-followup');submit.disabled=true;try{const j=await api(`/api/jobs/${state.selected}/followup`,{purpose:$('followup-purpose').value,request:$('followup-request').value,allow_edit:$('followup-edit').checked,required_files:$('followup-required').value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean)});$('followup-dialog').close();await selectJob(j.id);}catch(error){$('followup-error').textContent=error.message;}finally{submit.disabled=false;}});
$('load-changes').addEventListener('click',()=>loadChanges().catch(e=>notice(e.message)));$('load-evidence').addEventListener('click',()=>loadEvidence().catch(e=>notice(e.message)));

function openScience(){
  const jid=state.selected,job=state.detail.job,dialog=node('dialog');dialog.setAttribute('aria-label','Claude Science 연결');
  const form=node('div');dialog.append(form);form.append(node('h2','Claude Science 연결'),node('p','MCP 커넥터를 연결하면 요청 읽기·결과 반환이 자동화됩니다. Science에서 작업 시작은 직접 요청하세요. 복사·붙여넣기도 사용할 수 있습니다.','quiet'));
  const setupBox=node('div');form.append(button('MCP 연결 설정 보기',async()=>{const cfg=await api('/api/science-mcp/setup',{}),s=cfg.science;setupBox.replaceChildren(node('p','Science의 Python으로 실행하며 전용 로컬 폴더로 요청·결과를 교환합니다. 먼저 아래 경로 권한을 직접 설정한 뒤 Science를 재시작하세요.','quiet'));if(!s.runtime_available)setupBox.append(node('p','Science 실행 환경을 찾지 못했습니다. Science 설치·초기화를 먼저 완료하세요.','form-error'));for(const [label,value] of [['Name',cfg.name],['Command line',s.command_line],['Environment variables (KEY=value per line)',s.environment],['config.toml · 경로 허용',s.sandbox_config]]){const field=node('textarea');field.readOnly=true;field.rows=label.startsWith('config')?4:2;field.value=value;field.setAttribute('aria-label',label);setupBox.append(node('p',label),field,button(label+' 복사',()=>navigator.clipboard.writeText(value)));}setupBox.append(node('p','~/.claude-science/config.toml에 적용합니다. 기존 [sandbox]와 경로 목록이 있으면 항목을 합치고 중복 표를 만들지 마세요. 읽기는 커넥터 전용 폴더 1개, 쓰기는 전달 폴더 1개만 허용합니다. 연구 원본·앱 전체 폴더는 넣지 마세요.','quiet'),node('p','Science 설정 → Connectors → Add connector → Local command에 위 값을 입력하세요. 연결 키는 외부에 공유하지 마세요. 도구 승인은 직접 확인하며, 등록 성공과 실제 결과 전달 성공은 별개입니다.','quiet'));}),setupBox);
  const input=node('textarea');input.rows=3;input.maxLength=8000;input.placeholder='Science에 맡길 추가 분석';input.setAttribute('aria-label','Science 추가 요청');form.append(input);
  form.append(button('요청 준비',async()=>{const r=await api(`/api/jobs/${jid}/science`,{action:'prepare',request:input.value});renderItem(r.handoff);await refresh();}));
  const status=node('p','Science 상태 확인 중…','quiet');status.setAttribute('role','status');
  async function check(action){status.textContent=action==='open'?'Science 실행을 확인하는 중…':'Science 상태 확인 중…';try{const r=await api(`/api/jobs/${jid}/science`,{action});status.textContent=r.message;status.className=r.ok?'quiet':'form-error';}catch(e){status.textContent=e.message;status.className='form-error';}}
  form.append(status,button('이 PC의 Science 열기',()=>check('open')),button('상태 다시 확인',()=>check('status')));
  function renderItem(item){const box=node('details');box.open=true;box.append(node('summary',new Date(item.created*1000).toLocaleString()+' · '+({prepared:'전달 준비',imported:'결과 가져옴 · 검증 전',linked:'후속 작업 연결'}[item.status])));
    box.append(node('p',item.mcp_enabled?'MCP 전달 허용됨'+(item.mcp_read_at?' · 요청 읽음':' · 아직 읽기 기록 없음'):'MCP에 공개되지 않은 요청','quiet'));
    if(!item.result_file){const label=node('label','결과 반환 후 Claude 종합·Codex 검토 자동 시작'),auto=node('input');auto.type='checkbox';auto.checked=item.auto_continue??true;label.prepend(auto);box.append(label,button(item.mcp_enabled?'MCP 전달 설정 저장':'MCP로 전달 허용',async()=>{const r=await api(`/api/jobs/${jid}/science`,{action:'share',id:item.id,enabled:true,auto_continue:auto.checked});box.remove();renderItem(r.handoff);await refresh();}));}
    if(item.mcp_enabled)box.append(button('MCP 전달 해제',async()=>{const r=await api(`/api/jobs/${jid}/science`,{action:'share',id:item.id,enabled:false});box.remove();renderItem(r.handoff);await refresh();}));
    const launchText=`Claudex의 get_request(job_id="${jid}", handoff_id="${item.id}")로 요청을 읽고 분석해줘. 결과·출처·한계는 submit_result로 같은 ID에 반환해줘. 새 문헌이나 권한이 필요하면 먼저 나에게 물어봐.`;
    box.append(button('Science 시작 문장 복사',()=>navigator.clipboard.writeText(launchText)));
    const requestBox=node('div');box.append(button('요청 다시 보기 · 복사',async()=>{const response=await fetch(`/api/artifacts/${jid}/${encodeURIComponent(item.request_file)}`,{headers:{Authorization:'Bearer '+state.token}});if(!response.ok)throw new Error('저장된 요청을 열 수 없습니다.');const packet=node('textarea');packet.rows=8;packet.readOnly=true;packet.value=await response.text();packet.setAttribute('aria-label','Science에 전달할 요청');requestBox.replaceChildren(packet,button('요청 복사',async()=>{await navigator.clipboard.writeText(packet.value);notice('요청을 복사했습니다. Science에 붙여넣으세요.');}));}),requestBox);
    if(!item.result_file){const result=node('textarea');result.rows=6;result.maxLength=100000;result.placeholder='Science 결과를 출처·계산 내용과 함께 붙여넣으세요.';result.setAttribute('aria-label','Science 결과 본문');box.append(result,button('결과 가져오기',async()=>{const r=await api(`/api/jobs/${jid}/science`,{action:'return',id:item.id,text:result.value});box.remove();renderItem(r.handoff);await refresh();}));}
    else box.append(node('p',item.result_file),button(item.child_id?'연결된 작업 보기':'Claude 종합 · Codex 검토 시작',async()=>{const r=item.child_id?{child_id:item.child_id}:await api(`/api/jobs/${jid}/science`,{action:'continue',id:item.id});dialog.close();await selectJob(r.child_id);}));
    form.append(box);
  }
  for(const item of job.science_handoffs||[])renderItem(item);
  form.append(button('닫기',()=>dialog.close()));dialog.addEventListener('close',()=>dialog.remove());document.body.append(dialog);dialog.showModal();check('status');
}

function renderRuntimeEnvironment(events){
  const target=$('runtime-environment');if(!target)return;const signature=JSON.stringify([state.selected,events.filter(e=>['runtime_environment','hook'].includes(e.kind))]);if(target.dataset.signature===signature)return;target.dataset.signature=signature;const env={},hookCounts={};
  for(const e of events){if(e.subagent_id)continue;const p=e.provider||e.actor;if(e.kind==='runtime_environment')env[p]={...env[p],...e};if(e.kind==='hook')hookCounts[p]=(hookCounts[p]||0)+1;}
  target.replaceChildren();
  for(const p of ['claude','codex']){const data=env[p],section=node('div',undefined,'runtime-provider');section.append(node('strong',names[p]));
    if(!data){section.append(node('p','환경 관측 정보가 아직 없습니다.','quiet'));target.append(section);continue;}
    for(const [key,label] of [['skills','스킬'],['plugins','플러그인'],['commands','명령'],['mcp','MCP'],['hooks','훅']]){
      const item=data[key];if(!item)continue;let text=item.status==='observed'?(key==='mcp'?`${item.connected??'?'} / ${item.total??'?'} 연결`:String(item.count??'?')+'개 인식'):item.status==='configured'?'설정 확인 · 실행 미확인':item.status==='unavailable'?'조회 불가':'미확인';
      if(key==='hooks'&&item.configured_count!=null)text=`${item.configured_count}개 설정 · ${item.enabled_count??'?'}개 활성 · 신뢰 ${item.trusted_count??'미확인'}`;
      section.append(node('p',label+' · '+text));
      if(item.names?.length){const detail=node('details');detail.append(node('summary',label+' 목록'),node('p',item.names.join(' · '),'quiet'));section.append(detail);}
    }
    section.append(node('p','훅 이벤트 '+(hookCounts[p]||0)+'건 관측','quiet'));target.append(section);
  }
}

// Workbench phases, not model prose, are the source of the progress checklist.
function stageItems(job){
  const phases=[['baseline','기존 상태 확인']];
  if(job.review==='full')phases.push(['plan','계획 작성'],['plan_review','계획 검토']);
  phases.push(['work','작업 진행']);if(job.review!=='none')phases.push(['final_review','최종 검토']);
  const index=phases.findIndex(([key])=>key===job.phase),terminal=job.status==='completed';
  return phases.map(([key,label],i)=>{
    const done=terminal||(key==='plan_review'&&job.plan_approved)||(key==='work'&&job.work_done)||(i<index&&key!=='final_review');
    const current=!done&&key===job.phase;
    return {key,label,state:done?'done':current?'current':'pending',detail:done?'완료':current?(statusNames[job.status]||job.status):'대기'};
  });
}
function renderStages(job){
  const target=$('stage-rail'),items=stageItems(job),key=JSON.stringify([job.id,job.status,items]);if(target.dataset.signature===key)return;target.dataset.signature=key;
  const complete=job.status==='completed',fold=remembered(node('details',undefined,'stage-checklist'),job.id+':stages:'+complete);
  if(!paneState.has(job.id+':stages:'+complete))fold.open=!complete;
  const count=items.filter(i=>i.state==='done').length;fold.append(node('summary',complete?`${count}개 단계 완료`:`작업 흐름 · ${count} / ${items.length} 완료`));
  const list=node('ol',undefined,'stage-list');for(const item of items){const row=node('li',undefined,'stage-item');row.dataset.state=item.state;row.append(node('strong',item.label),node('small',item.detail));if(item.state==='current')row.setAttribute('aria-current','step');list.append(row);}fold.append(list);target.replaceChildren(fold);
}

let artifactSequence=0,artifactUrl=null;
function clearArtifactPreview(){artifactSequence++;if(artifactUrl)URL.revokeObjectURL(artifactUrl);artifactUrl=null;const target=$('artifact-preview');target.hidden=true;target.replaceChildren();$('result-body').hidden=false;}
async function downloadArtifact(jid,file){
  const response=await fetch(`/api/artifacts/${jid}/${encodeURIComponent(file)}`,{headers:{Authorization:'Bearer '+state.token}});if(!response.ok)throw new Error('결과 파일을 다운로드할 수 없습니다.');
  const url=URL.createObjectURL(await response.blob()),a=node('a');a.href=url;a.download=file;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
async function previewBytes(response){
  const limit=50*1024*1024;if(Number(response.headers.get('Content-Length'))>limit){await response.body?.cancel();throw new Error('50 MB가 넘는 파일은 다운로드해서 확인하세요.');}
  const reader=response.body.getReader(),chunks=[];let size=0;
  try{while(true){const {value,done}=await reader.read();if(done)break;size+=value.length;if(size>limit)throw new Error('50 MB가 넘는 파일은 다운로드해서 확인하세요.');chunks.push(value);}return new Blob(chunks);}
  finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
}
async function openArtifact(jid,file,endpoint=null,line=0){
  endpoint=endpoint||`/api/artifacts/${jid}/${encodeURIComponent(file)}`;
  if(state.selected!==jid)return;clearArtifactPreview();const request=artifactSequence,target=$('artifact-preview');target.hidden=false;$('result-body').hidden=true;setView('result');
  const header=node('div',undefined,'artifact-preview-heading'),title=node('strong',file),controls=node('div',undefined,'artifact-controls');
  header.append(title,button('작업 결과로 돌아가기',()=>clearArtifactPreview()));target.append(header,controls);
  const body=node('div',undefined,'artifact-preview-body');body.setAttribute('aria-live','polite');body.append(node('p','파일을 읽는 중…','quiet'));target.append(body);
  controls.append(button('다운로드',async()=>{const response=await fetch(endpoint,{headers:{Authorization:'Bearer '+state.token}});if(!response.ok)throw new Error('파일을 다운로드할 수 없습니다.');const url=URL.createObjectURL(await response.blob()),a=node('a');a.href=url;a.download=file;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}),button('변경·근거 보기',async()=>{if(state.selected!==jid)return;setView('changes');await loadChanges();}));
  const ext=file.split('.').at(-1).toLowerCase(),textTypes=['md','txt','json','csv','log','py','js','ts','css','html','htm','svg','yaml','yml','toml','xml','tex'];
  const imageTypes={png:'image/png',jpg:'image/jpeg',jpeg:'image/jpeg',webp:'image/webp',gif:'image/gif'};
  if(window.webkit?.messageHandlers?.workbench)controls.append(button('macOS 문서 미리보기',()=>nativeSend({action:'preview',endpoint,name:file})));
  if(!textTypes.includes(ext)&&!imageTypes[ext]&&ext!=='pdf'){body.replaceChildren(node('p',window.webkit?.messageHandlers?.workbench?'macOS 문서 미리보기 버튼으로 확인하세요. 지원 여부는 설치된 문서 미리보기 기능에 따릅니다.':'이 형식은 다운로드해서 확인하세요.','quiet'));return;}
  try{
    const response=await fetch(endpoint,{headers:{Authorization:'Bearer '+state.token}});if(!response.ok){const error=await response.json().catch(()=>({}));throw new Error(error.error||'파일을 열 수 없습니다.');}
    const blob=await previewBytes(response);if(request!==artifactSequence||state.selected!==jid)return;
    if(ext==='pdf'){artifactUrl=URL.createObjectURL(new Blob([blob],{type:'application/pdf'}));const frame=node('iframe');frame.title=file+' PDF 미리보기';frame.src=artifactUrl;body.replaceChildren(frame);return;}
    if(imageTypes[ext]){artifactUrl=URL.createObjectURL(new Blob([blob],{type:imageTypes[ext]}));const img=node('img');img.src=artifactUrl;img.alt=file;img.addEventListener('error',()=>body.replaceChildren(node('p','이미지를 표시할 수 없습니다. 다운로드해서 확인하세요.','form-error')));body.replaceChildren(img);return;}
    const fullText=await blob.text(),text=fullText.slice(0,200000);if(request!==artifactSequence||state.selected!==jid)return;
    const preview=node('button','미리보기','secondary'),source=node('button','원문','secondary');preview.type=source.type='button';const group=node('div',undefined,'preview-modes');group.setAttribute('role','group');group.setAttribute('aria-label','파일 표시 방식');group.append(preview,source);controls.prepend(group);
    const show=(raw)=>{
      preview.setAttribute('aria-pressed',String(!raw));source.setAttribute('aria-pressed',String(raw));body.replaceChildren();
      if(fullText.length>200000)body.append(node('p','큰 텍스트의 첫 200,000자만 표시합니다. 전체 내용은 다운로드로 확인하세요.','quiet'));
      if(raw||!['md','html','htm'].includes(ext)){const pre=node('pre',undefined,'artifact-source');if(line>0){const lines=text.split('\n'),n=Math.min(line,lines.length);pre.append(document.createTextNode(lines.slice(0,n-1).join('\n')+(n>1?'\n':'')),node('mark',lines[n-1]||'','source-line'),document.createTextNode('\n'+lines.slice(n).join('\n')));body.append(pre);pre.querySelector('mark')?.scrollIntoView({block:'center'});}else{pre.textContent=text;body.append(pre);}}
      else if(ext==='md')body.append(markdown(text));
      else{
        // Generated HTML has no script, same-origin, form, popup or external-resource privileges.
        const frame=node('iframe');frame.title=file+' 정적 미리보기';frame.setAttribute('sandbox','');frame.referrerPolicy='no-referrer';
        frame.srcdoc=`<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; form-action 'none'; base-uri 'none'">`+text;
        body.append(node('p','정적 미리보기 · 스크립트와 외부 리소스는 실행하지 않습니다.','quiet'),frame);
      }
    };
    preview.addEventListener('click',()=>show(false));source.addEventListener('click',()=>show(true));show(false);
  }catch(error){if(request===artifactSequence&&state.selected===jid)body.replaceChildren(node('p',error.message,'form-error'));}
}


function nativeSend(value){const bridge=window.webkit?.messageHandlers?.workbench;if(!bridge)return false;bridge.postMessage(value);return true;}
window.workbenchFiles=(target,paths)=>{
  if(!['project','required-files','followup-required'].includes(target)||!Array.isArray(paths)||paths.some(p=>typeof p!=='string'||!p.startsWith('/')))return;
  const input=$(target);if(!input?.closest('dialog[open]'))return;
  const next=target==='project'?paths[0]:[...new Set([...input.value.split('\n').filter(Boolean),...paths])].join('\n');
  if(next===undefined)return;
  if(target!=='project'&&next.split('\n').length>100){notice('필수 파일은 최대 100개입니다.');return;}
  input.value=next;input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));input.focus();
};
window.workbenchDrop=(paths,x,y)=>{
  const target=document.elementFromPoint(x,y)?.closest('[data-native-drop]')?.dataset.nativeDrop;
  if(!target){notice('새 작업의 폴더 또는 필수 파일 입력란에 놓아주세요.');return;}
  window.workbenchFiles(target,target==='project'?paths.filter(p=>p.directory).map(p=>p.path):paths.filter(p=>!p.directory).map(p=>p.path));
};
function setupFileSelection(){
  for(const id of ['project','required-files','followup-required']){
    const input=$(id);input.dataset.nativeDrop=id;
    const pick=button(id==='project'?'Finder에서 폴더 선택':'Finder에서 파일 선택',()=>{if(!nativeSend({action:'pick',target:id}))notice('Finder 선택과 끌어놓기는 설치된 Mac 앱에서 사용할 수 있습니다. 브라우저에서는 절대 경로를 입력하세요.');});
    pick.classList.add('file-pick');input.after(pick);
    input.addEventListener('dragover',e=>{if([...e.dataTransfer.types].includes('Files')){e.preventDefault();input.classList.add('drop-active');}});
    input.addEventListener('dragleave',()=>input.classList.remove('drop-active'));
    input.addEventListener('drop',e=>{e.preventDefault();input.classList.remove('drop-active');if(!nativeSend({action:'drop',target:id}))notice('파일 끌어놓기는 설치된 Mac 앱에서 사용할 수 있습니다.');});
  }
  $('project-help').textContent+=' Mac 앱에서는 폴더를 입력란에 끌어놓을 수 있습니다.';
  $('instruction-form').addEventListener('submit',async e=>{
    e.preventDefault();const jid=state.selected,input=$('instruction-text'),submit=e.currentTarget.querySelector('button'),text=input.value;
    submit.disabled=true;try{await api(`/api/jobs/${jid}/instruction`,{text});if(state.selected===jid){input.value='';sessionStorage.removeItem('instruction:'+jid);$('instruction-status').textContent='접수됨 · 다음 작업 단계 전달 대기';await refresh();}}catch(error){$('instruction-status').textContent=error.message;}finally{submit.disabled=false;}
  });
  $('instruction-text').addEventListener('input',()=>sessionStorage.setItem('instruction:'+state.selected,$('instruction-text').value));
}
function renderInstructions(job){
  const section=$('instruction-section'),items=job.instructions||[],active=['queued','running','waiting'].includes(job.status);
  section.hidden=!active&&!items.length;$('instruction-form').hidden=!active;
  if(section.dataset.job!==job.id){section.dataset.job=job.id;$('instruction-text').value=sessionStorage.getItem('instruction:'+job.id)||'';$('instruction-status').textContent='';}
  renderIfChanged('instruction-history',[job.status,items],()=>{const list=$('instruction-history');list.replaceChildren();for(const item of items){const row=node('details');row.append(node('summary',`${item.status==='pending'?(active?'전달 대기':'미전달 · 이어서 실행 필요'):'작업 단계에 전달됨 · 결과 확인 필요'} · ${item.text.slice(0,60)}`),node('p',item.text));list.append(row);}});
}
async function compareResults(jid,other){
  const data=await api(`/api/jobs/${jid}/compare?other=${encodeURIComponent(other)}`),dialog=node('dialog',undefined,'comparison-dialog');dialog.setAttribute('aria-labelledby','compare-title');
  const heading=node('div',undefined,'dialog-heading'),title=node('h2','수정 전후 결과 비교');title.id='compare-title';heading.append(title,button('닫기',()=>dialog.close()));dialog.append(heading,node('p',data.note,'quiet'));
  const tabs=node('div',undefined,'workspace-actions'),content=node('div');dialog.append(tabs,content);
  const parallel=()=>{const columns=node('div',undefined,'comparison-columns');for(const [label,item] of [['이전 결과',data.before],['후속 결과',data.after]]){const section=node('section');section.dataset.sourceJob=item.id;section.append(node('h3',label+' · '+item.title),markdown(item.result||'아직 결과가 없습니다.'));columns.append(section);}content.replaceChildren(columns);};
  const changes=()=>{content.replaceChildren(node('pre',data.diff||'표시 범위에서 결과 본문의 차이가 없습니다.','diff-view'));};
  const reviews=()=>{const columns=node('div',undefined,'comparison-columns');for(const [label,item] of [['이전 검토',data.before],['후속 검토',data.after]]){const section=node('section'),r=item.review;section.append(node('h3',label+' · '+(r.verdict||'검토 없음')),node('p',r.summary||''));for(const f of r.findings||[])section.append(detailBox(`${f.id||''} · ${f.severity||''} · ${f.path||f.title||''}`,[f.evidence,f.fix].filter(Boolean).join('\n')));columns.append(section);}content.replaceChildren(columns);};
  for(const [label,show] of [['나란히 보기',parallel],['변경 부분',changes],['검토 지적 비교',reviews]]){const b=button(label,()=>{for(const child of tabs.children)child.setAttribute('aria-pressed',String(child===b));show();});b.setAttribute('aria-pressed',String(label==='나란히 보기'));tabs.append(b);}
  if(data.truncated)dialog.append(node('p','긴 결과는 일부만 비교합니다. 전체 내용은 각 작업에서 확인하세요.','quiet'));parallel();dialog.addEventListener('close',()=>dialog.remove());document.body.append(dialog);dialog.showModal();
}
async function openSource(jid,path){
  if(state.selected!==jid)return;
  // Local file links are resolved by the server against this job's allowed source roots.
  let line=0;const match=path.match(/:(\d+)(?:-\d+)?$/);if(match){line=Number(match[1]);path=path.slice(0,match.index);}
  try{path=decodeURIComponent(path);}catch{}
  const file=path.split('/').at(-1),artifact=(state.detail.artifacts||[]).includes(path)?path:null;
  if(artifact){await openArtifact(jid,artifact);return;}
  const endpoint=`/api/jobs/${jid}/source?path=${encodeURIComponent(path)}`,ext=file.split('.').at(-1).toLowerCase();
  if(['pdf','pptx','docx','xlsx','pages','numbers','key','rtf','odt','hwpx','hwp'].includes(ext)&&nativeSend({action:'preview',endpoint,name:file}))return;
  await openArtifact(jid,file,endpoint,line);
}
