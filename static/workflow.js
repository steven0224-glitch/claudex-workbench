'use strict';
const chatIcons={"claude": "<svg fill=\"#a45236\" fill-rule=\"evenodd\" height=\"1em\" style=\"flex:none;line-height:1\" viewBox=\"0 0 24 24\" width=\"1em\" xmlns=\"http://www.w3.org/2000/svg\"><title>Claude</title><path d=\"M4.709 15.955l4.72-2.647.08-.23-.08-.128H9.2l-.79-.048-2.698-.073-2.339-.097-2.266-.122-.571-.121L0 11.784l.055-.352.48-.321.686.06 1.52.103 2.278.158 1.652.097 2.449.255h.389l.055-.157-.134-.098-.103-.097-2.358-1.596-2.552-1.688-1.336-.972-.724-.491-.364-.462-.158-1.008.656-.722.881.06.225.061.893.686 1.908 1.476 2.491 1.833.365.304.145-.103.019-.073-.164-.274-1.355-2.446-1.446-2.49-.644-1.032-.17-.619a2.97 2.97 0 01-.104-.729L6.283.134 6.696 0l.996.134.42.364.62 1.414 1.002 2.229 1.555 3.03.456.898.243.832.091.255h.158V9.01l.128-1.706.237-2.095.23-2.695.08-.76.376-.91.747-.492.584.28.48.685-.067.444-.286 1.851-.559 2.903-.364 1.942h.212l.243-.242.985-1.306 1.652-2.064.73-.82.85-.904.547-.431h1.033l.76 1.129-.34 1.166-1.064 1.347-.881 1.142-1.264 1.7-.79 1.36.073.11.188-.02 2.856-.606 1.543-.28 1.841-.315.833.388.091.395-.328.807-1.969.486-2.309.462-3.439.813-.042.03.049.061 1.549.146.662.036h1.622l3.02.225.79.522.474.638-.079.485-1.215.62-1.64-.389-3.829-.91-1.312-.329h-.182v.11l1.093 1.068 2.006 1.81 2.509 2.33.127.578-.322.455-.34-.049-2.205-1.657-.851-.747-1.926-1.62h-.128v.17l.444.649 2.345 3.521.122 1.08-.17.353-.608.213-.668-.122-1.374-1.925-1.415-2.167-1.143-1.943-.14.08-.674 7.254-.316.37-.729.28-.607-.461-.322-.747.322-1.476.389-1.924.315-1.53.286-1.9.17-.632-.012-.042-.14.018-1.434 1.967-2.18 2.945-1.726 1.845-.414.164-.717-.37.067-.662.401-.589 2.388-3.036 1.44-1.882.93-1.086-.006-.158h-.055L4.132 18.56l-1.13.146-.487-.456.061-.746.231-.243 1.908-1.312-.006.006z\"></path></svg>", "codex": "<svg fill=\"#202528\" fill-rule=\"evenodd\" height=\"1em\" style=\"flex:none;line-height:1\" viewBox=\"0 0 24 24\" width=\"1em\" xmlns=\"http://www.w3.org/2000/svg\"><title>OpenAI</title><path d=\"M9.205 8.658v-2.26c0-.19.072-.333.238-.428l4.543-2.616c.619-.357 1.356-.523 2.117-.523 2.854 0 4.662 2.212 4.662 4.566 0 .167 0 .357-.024.547l-4.71-2.759a.797.797 0 00-.856 0l-5.97 3.473zm10.609 8.8V12.06c0-.333-.143-.57-.429-.737l-5.97-3.473 1.95-1.118a.433.433 0 01.476 0l4.543 2.617c1.309.76 2.189 2.378 2.189 3.948 0 1.808-1.07 3.473-2.76 4.163zM7.802 12.703l-1.95-1.142c-.167-.095-.239-.238-.239-.428V5.899c0-2.545 1.95-4.472 4.591-4.472 1 0 1.927.333 2.712.928L8.23 5.067c-.285.166-.428.404-.428.737v6.898zM12 15.128l-2.795-1.57v-3.33L12 8.658l2.795 1.57v3.33L12 15.128zm1.796 7.23c-1 0-1.927-.332-2.712-.927l4.686-2.712c.285-.166.428-.404.428-.737v-6.898l1.974 1.142c.167.095.238.238.238.428v5.233c0 2.545-1.974 4.472-4.614 4.472zm-5.637-5.303l-4.544-2.617c-1.308-.761-2.188-2.378-2.188-3.948A4.482 4.482 0 014.21 6.327v5.423c0 .333.143.571.428.738l5.947 3.449-1.95 1.118a.432.432 0 01-.476 0zm-.262 3.9c-2.688 0-4.662-2.021-4.662-4.519 0-.19.024-.38.047-.57l4.686 2.71c.286.167.571.167.856 0l5.97-3.448v2.26c0 .19-.07.333-.237.428l-4.543 2.616c-.619.357-1.356.523-2.117.523zm5.899 2.83a5.947 5.947 0 005.827-4.756C22.287 18.339 24 15.84 24 13.296c0-1.665-.713-3.282-1.998-4.448.119-.5.19-.999.19-1.498 0-3.401-2.759-5.947-5.946-5.947-.642 0-1.26.095-1.88.31A5.962 5.962 0 0010.205 0a5.947 5.947 0 00-5.827 4.757C1.713 5.447 0 7.945 0 10.49c0 1.666.713 3.283 1.998 4.448-.119.5-.19 1-.19 1.499 0 3.401 2.759 5.946 5.946 5.946.642 0 1.26-.095 1.88-.309a5.96 5.96 0 004.162 1.713z\"></path></svg>"};
// Render public messages only. Tool output and private reasoning stay out of chat.
function conversationEntries(job,events){
  const entries=[{id:'request',actor:'user',label:'작업 요청',text:job.request,at:job.created}];
  const lastText=new Map();
  for(const e of events){
    const actor=e.actor||'host',scope=actor+':'+(e.phase||'')+':'+(e.subagent_id||'');
    if(e.kind==='execution'){lastText.delete(scope);}
    else if(e.kind==='review'&&e.review){
      const r=e.review;
      entries.push({...e,label:'독립 검토 · '+r.verdict,text:r.summary,review:r});
    }else if(['message','result'].includes(e.kind)&&e.text){
      if(actor==='host')continue;
      // Review result is the same structured verdict already emitted as review.
      if(e.kind==='result'&&e.phase?.endsWith('review'))continue;
      if(e.kind==='result'&&lastText.get(scope)===e.text)continue;
      lastText.set(scope,e.text);
      entries.push({...e,label:(phaseNames[e.phase]||'진행 메시지')+(e.subagent_id?' · 하위 작업':''),text:e.text});
    }else if(e.kind==='question')entries.push({...e,label:'사용자에게 질문',text:e.message});
    else if(e.kind==='failure')entries.push({...e,actor:'host',label:'실행 실패',text:e.error});
  }
  return entries;
}
function chatAvatar(actor){
  const avatar=node('span',undefined,'chat-avatar '+actor);
  const icon=chatIcons[actor==='science'?'claude':actor];
  if(icon){const img=node('img');img.src='data:image/svg+xml,'+encodeURIComponent(icon);img.alt='';img.width=24;img.height=24;avatar.append(img);}
  else avatar.textContent=actor==='user'?'나':'↔';
  avatar.setAttribute('aria-hidden','true');return avatar;
}
function conversationModels(job,events){
  const scopes=new Map(),labels=new Map();let current=null;
  const describe=m=>modelLabel(m.actual||m.model,m.effort);
  for(const e of events){
    if(!['claude','codex'].includes(e.actor))continue;
    const key=e.actor+':'+(e.phase||'')+':'+(e.subagent_id||'');
    let m=scopes.get(key)||{...job.execution?.[e.actor]};
    if(e.kind==='execution'){m={model:e.model,effort:e.effort};scopes.set(key,m);if(!e.subagent_id)current={key,actor:e.actor,phase:e.phase};}
    if(e.kind==='session'||e.kind==='message'){
      if(typeof e.model==='string'&&e.model)m.actual=e.model;
      if(e.kind==='session'&&e.effort){m.effort=e.effort;m.effortObserved=true;}
    }
    if(e.kind==='review'&&Array.isArray(e.observed_models)){
      const models=e.observed_models.filter(x=>typeof x==='string'&&x);if(models.length)m.actual=models.join(', ');
    }
    scopes.set(key,m);labels.set(String(e.id),describe(m));
  }
  return {labels,current:current&&current.phase===job.phase?`${names[current.actor]} · ${describe(scopes.get(current.key))}`:''};
}
function joinedConversation(detail){
  const source=detail.conversation;
  if(!source?.jobs)return {root:detail.job.id,entries:conversationEntries(detail.job,detail.events),models:conversationModels(detail.job,detail.events),latest:detail.job};
  const labels=new Map(),entries=[...(source.science||[])];
  for(const record of source.jobs){
    const {job,events}=record,models=conversationModels(job,events);
    for(const e of conversationEntries(job,events)){
      if(e.id==='request'&&job.id!==source.root&&!job.chat_request)continue;
      const original=String(e.id),entry={...e,id:job.id+':'+e.id,source_job:job.id};
      if(e.id==='request'&&job.chat_request){entry.text=job.chat_request;entry.label=job.status==='queued'?'다음 작업 대기':statusNames[job.status]||job.status;}
      entries.push(entry);
      if(models.labels.has(original))labels.set(entry.id,models.labels.get(original));
    }
  }
  const latest=source.jobs.at(-1).job;
  const active=source.jobs.find(r=>['running','waiting'].includes(r.job.status));
  const current=active?conversationModels(active.job,active.events).current:'';
  entries.sort((a,b)=>(a.at||0)-(b.at||0)||String(a.id).localeCompare(String(b.id)));
  return {root:source.root,entries,models:{labels,current},latest,active:active?.job};
}
function renderConversation(detail){
  const {job}=detail,joined=joinedConversation(detail),{models}=joined;
  const feed=$('chat-feed'),reset=feed.dataset.job!==joined.root;
  const follow=reset||feed.scrollHeight-feed.scrollTop-feed.clientHeight<72;
  if(reset){feed.replaceChildren();feed.dataset.job=joined.root;}
  const existing=new Map(Array.from(feed.children,e=>[e.dataset.event,e]));
  let added=false;
  let previous=null;
  for(const e of joined.entries){
    const signature=JSON.stringify([e.actor,e.kind,e.text,e.review,models.labels.get(String(e.id))]);
    if(existing.has(String(e.id))){const card=existing.get(String(e.id));if(card.dataset.signature===signature){const label=card.querySelector('[data-field="label"]');if(label&&label.textContent!==e.label)label.textContent=e.label;previous=card;continue;}card.remove();}
    const actor=['claude','codex','science','user'].includes(e.actor)?e.actor:'host';
    const card=node('article',undefined,'chat-message '+actor);card.dataset.event=e.id;card.dataset.signature=signature;
    const content=node('div',undefined,'chat-content'),meta=node('div',undefined,'chat-meta');
    const label=node('span',e.label);label.dataset.field='label';
    meta.append(node('strong',({user:'나',host:'Workbench',codex:'Codex · GPT',claude:'Claude',science:'Claude Science'})[actor]),label);
    if(e.source_job&&e.source_job!==job.id){const link=node('button','작업 열기','chat-job-link');link.type='button';link.addEventListener('click',()=>selectJob(e.source_job));meta.append(link);}
    if(models.labels.has(String(e.id)))meta.append(node('span',models.labels.get(String(e.id)),'chat-model'));
    if(e.at){const time=node('time',new Date(e.at*1000).toLocaleTimeString('ko-KR',{hour:'2-digit',minute:'2-digit'}));time.dateTime=new Date(e.at*1000).toISOString();meta.append(time);}
    const bubble=node('div',undefined,'chat-bubble');
    if(e.kind==='failure'){
      const details=node('details',undefined,'chat-failure');
      details.append(node('summary','실행 실패 · 상세 내용 보기'),markdown(e.text||''));bubble.append(details);
    }else bubble.append(markdown(e.text||''));
    if(e.review){
      for(const f of e.review.findings||[]){const finding=node('details');finding.append(node('summary',`${f.id} · ${f.severity} · ${f.path||''}`),markdown(f.evidence||''),markdown(f.fix||''));bubble.append(finding);}
      const scope=node('details');scope.append(node('summary','확인 범위와 한계'));
      for(const [key,label] of [['coverage','확인 범위'],['limitations','한계']]){scope.append(node('strong',label));for(const value of e.review[key]||[])scope.append(node('p',value));}bubble.append(scope);
    }
    content.append(meta,bubble);card.append(chatAvatar(actor),content);feed.insertBefore(card,previous?previous.nextSibling:feed.firstChild);previous=card;added=true;
  }
  const shown=joined.active||joined.latest,active=['running','waiting'].includes(shown.status)&&models.current;
  $('chat-status').textContent=`${statusNames[shown.status]||shown.status} · ${phaseNames[shown.phase]||shown.phase||''}${active?' · '+models.current:''}`;
  $('chat-input').placeholder=['running','waiting','queued'].includes(joined.latest.status)?'추가 요청 · 현재 작업이 끝난 뒤 실행':'추가 요청을 입력하세요';
  $('chat-permission').textContent=joined.latest.allow_edit?'원본 편집 허용':'원본 편집 안 함';
  refreshAccountUsage();
  if(follow&&added)requestAnimationFrame(()=>{feed.scrollTop=feed.scrollHeight;});
  if(follow)$('chat-latest').textContent='최신 메시지 ↓';
  else if(added)$('chat-latest').textContent='새 메시지 · 아래로 ↓';
}
$('chat-latest').addEventListener('click',()=>{$('chat-feed').scrollTop=$('chat-feed').scrollHeight;$('chat-latest').textContent='최신 메시지 ↓';});
$('chat-followup').addEventListener('click',()=>openFollowup('supplement'));
let accountUsage=null,usageFetching=false,usageAttempt=0;
async function refreshAccountUsage(force=false){
  if(usageFetching||(!force&&Date.now()-usageAttempt<120000)||document.hidden)return;
  usageFetching=true;usageAttempt=Date.now();$('refresh-account-usage').disabled=true;
  if(!accountUsage)$('account-usage-strip').textContent='사용량 조회 중…';
  try{accountUsage=await api('/api/account-usage');renderAccountUsage();}
  catch{$('account-usage-strip').textContent='사용량 조회 불가';$('account-usage-at').textContent='조회하지 못했습니다. 다시 시도하세요.';}
  finally{usageFetching=false;$('refresh-account-usage').disabled=false;}
}
function renderAccountUsage(){
  const strip=$('account-usage-strip'),detail=$('account-usage-detail');strip.replaceChildren();detail.replaceChildren();
  for(const provider of ['claude','codex']){
    const data=accountUsage[provider]||{},group=node('section'),rows=data.windows||[];group.append(node('h4',names[provider]));
    const summary=rows.map(w=>`${w.label} ${w.remaining==null?'—':w.remaining+'%'}`).join(' · ');
    const compact=node('span',names[provider]+' '+(summary||'조회 불가'));compact.title='계정 사용 한도 잔여량 · 미제공 항목은 —';strip.append(compact);
    if(data.error)group.append(node('p',data.error,'quiet'));
    for(const w of rows){const row=node('div',undefined,'quota-row'),label=node('div',`${w.label} · ${w.remaining==null?'미제공':w.remaining+'% 남음'}`);row.append(label);
      if(w.remaining!=null){const meter=node('meter');meter.min=0;meter.max=100;meter.value=w.remaining;meter.setAttribute('aria-label',names[provider]+' '+w.label+' 잔여량');row.append(meter);}
      if(w.resets_at){const date=new Date(typeof w.resets_at==='number'?w.resets_at*1000:w.resets_at);if(!isNaN(date.getTime()))row.append(node('small','초기화 '+date.toLocaleString('ko-KR')));}
      group.append(row);
    }detail.append(group);
  }
  $('account-usage-at').textContent='조회 '+new Date(accountUsage.checked_at*1000).toLocaleTimeString('ko-KR')+' · 계정 전체 사용 한도 · 최대 1분 캐시';
}
$('chat-models').addEventListener('click',()=>{
  const job=joinedConversation(state.detail).latest,settings=job.execution||{};
  $('model-dialog').dataset.job=job.id;
  for(const p of ['claude','codex']){$('edit-'+p+'-model').value=settings[p]?.model||'';$('edit-'+p+'-effort').value=settings[p]?.effort||'';}
  $('model-error').textContent='';$('model-dialog').showModal();refreshAccountUsage();
});
$('close-model-dialog').addEventListener('click',()=>$('model-dialog').close());
$('refresh-account-usage').addEventListener('click',()=>refreshAccountUsage(true));
setInterval(()=>{if(state.token)refreshAccountUsage();},120000);
document.addEventListener('visibilitychange',()=>{if(state.token&&!document.hidden)refreshAccountUsage();});
$('model-form').addEventListener('submit',async e=>{
  e.preventDefault();$('save-models').disabled=true;$('model-error').textContent='';
  const values={};for(const p of ['claude','codex'])values[p]={model:$('edit-'+p+'-model').value.trim(),effort:$('edit-'+p+'-effort').value};
  try{await api(`/api/jobs/${$('model-dialog').dataset.job}/models`,values);$('model-dialog').close();$('chat-send-status').textContent='모델 설정 저장 · 다음 단계부터 적용';await refresh();}
  catch(error){$('model-error').textContent=error.message;}finally{$('save-models').disabled=false;}
});
let pendingChat=null;
$('chat-input').addEventListener('input',()=>{if(state.selected)state.drafts['chat:'+state.selected]=$('chat-input').value;});
$('chat-input').addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)&&!e.isComposing){e.preventDefault();$('chat-form').requestSubmit();}});
$('chat-form').addEventListener('submit',async e=>{
  e.preventDefault();if($('chat-send').disabled)return;
  const jid=state.selected,submitted=$('chat-input').value,text=submitted.trim();if(!jid||!text)return;
  if(!pendingChat||pendingChat.jid!==jid||pendingChat.text!==text)pendingChat={jid,text,message_id:crypto.randomUUID().replaceAll('-','')};
  $('chat-send').disabled=true;
  try{
    const child=await api(`/api/jobs/${jid}/message`,pendingChat);
    pendingChat=null;if(state.drafts['chat:'+jid]===submitted)delete state.drafts['chat:'+jid];
    if(state.selected===jid){if($('chat-input').value===submitted)$('chat-input').value='';$('chat-send-status').textContent=child.status==='queued'?'다음 작업으로 접수됨':'요청 접수됨';}
    await refresh();
  }catch(error){if(state.selected===jid)$('chat-send-status').textContent=error.message;}
  finally{$('chat-send').disabled=false;}
});
let workflowKey='', workflowData=null;
const paneState=new Map(), pageStarted=Date.now()/1000;
function button(text,action,cls='secondary'){const b=node('button',text,cls);b.type='button';b.addEventListener('click',async()=>{b.disabled=true;try{await action();}catch(e){notice(e.message);}finally{b.disabled=false;}});return b;}
function remembered(details,key){details.open=paneState.get(key)||false;details.addEventListener('toggle',()=>paneState.set(key,details.open));return details;}
function compactTimeline(events){
  const target=$('timeline');const signature=state.selected+':'+(events.at(-1)?.id||0);
  if(target.dataset.signature===signature)return;target.dataset.signature=signature;target.replaceChildren();
  const groups=[];
  for(const e of events){
    if(['status','result','usage','environment'].includes(e.kind))continue;
    const category=['tool','tool_result','hook','diagnostic','session'].includes(e.kind)?'도구·실행 기록':({message:'진행 메시지',question:'사용자 질문',review:'검토 결과',failure:'실행 실패'}[e.kind]||'작업 정보');
    const key=(e.actor||'host')+':'+(e.subagent_id||'')+':'+category,prior=groups.at(-1);
    if(prior?.key===key)prior.items.push(e);else groups.push({key,category,items:[e]});
  }
  function renderGroup(g){const d=remembered(node('details',undefined,'event-group'),state.selected+':event:'+g.items[0].id);const last=g.items.at(-1);d.append(node('summary',`${names[last.actor]||'Workbench'}${last.subagent_id?' · 하위 작업':''} · ${g.category} ${g.items.length}개 · ${new Date(last.at*1000).toLocaleTimeString('ko-KR',{hour:'2-digit',minute:'2-digit'})}`));
    let built=false;const fill=()=>{if(!d.open||built)return;built=true;for(const e of g.items){const content=e.text||e.message||e.error||e.review?.summary;d.append(content?markdown(content):detailBox(e.name||e.kind,e.input??e.content??e.item??e.event??e));}};d.addEventListener('toggle',fill);fill();return d;}
  if(groups.length>10){const older=remembered(node('details',undefined,'event-group'),state.selected+':older');older.append(node('summary',`이전 기록 ${groups.length-10}묶음 보기`));let built=false;const fill=()=>{if(older.open&&!built){built=true;for(const g of groups.slice(0,-10))older.append(renderGroup(g));}};older.addEventListener('toggle',fill);fill();target.append(older);}
  for(const g of groups.slice(-10))target.append(renderGroup(g));
}
async function refreshWorkflow(force=false){
  if(!state.detail)return;const job=state.detail.job,jid=job.id,key=jid+':'+job.updated+':'+(state.detail.events.at(-1)?.id||0);
  if(!force&&key===workflowKey)return;workflowKey=key;
  try{const d=await api(`/api/jobs/${jid}/workflow`);if(state.selected!==jid||workflowKey!==key)return;workflowData=d;renderFlow(d);renderDecisions(d);renderUsage(d.usage);}catch(e){workflowKey='';notice(e.message);}
}
function renderFlow(data){const target=$('workflow-summary');target.replaceChildren();target.append(node('h2','작업 흐름'));if(data.parent)target.append(button('이전 작업으로',()=>selectJob(data.parent)));
  for(const child of data.children){target.append(button(`${{fix:'수정',supplement:'보완 검토',recheck:'재검수',science:'Science → Claude 종합 → Codex 검토'}[child.kind]||'후속'} · ${statusNames[child.status]} · ${child.title}`,()=>selectJob(child.id),'flow-link'));}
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
    d.append(sel,reason,button('처분 저장',async()=>{await api(`/api/jobs/${state.selected}/decision`,{key:row.key,decision:sel.value,reason:reason.value});delete state.drafts['finding:'+row.key];await refreshWorkflow(true);}));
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
function renderUsage(u){const target=$('usage-panel');target.replaceChildren();target.append(node('p',state.detail.job.stage_calls===undefined?'이전 작업 · 시간과 단계 횟수 미집계':`실행 ${Math.round(u.active_seconds/60)}분 · 단계 시작 ${u.calls}회`));const controls=node('div',undefined,'limit-grid');
  const draftKey='limits:'+state.selected,draft=state.drafts[draftKey]||u.limits;const values={};for(const [key,label,max] of [['minutes','실행 시간 한도(분)',1440],['calls','단계 시작 한도(회)',100]]){const wrap=node('label',label),input=node('input');input.type='number';input.min=0;input.max=max;input.value=draft[key]??0;values[key]=input;input.addEventListener('input',()=>{state.drafts[draftKey]={minutes:values.minutes.value,calls:values.calls.value};});wrap.append(input);controls.append(wrap);}
  controls.append(button('한도 저장',async()=>{await api(`/api/jobs/${state.selected}/limits`,{minutes:Number(values.minutes.value),calls:Number(values.calls.value)});delete state.drafts[draftKey];await refreshWorkflow(true);}));target.append(controls,node('p','0은 제한 없음입니다. 한도는 작업별 누적값이며 재개해도 초기화하지 않습니다.','quiet'),node('p',u.note,'quiet'));
  const records=remembered(node('details'),state.selected+':usage');records.append(node('summary',`제공자 사용량 기록 ${u.records.length}개`));let built=false;const fill=()=>{if(!records.open||built)return;built=true;for(const r of u.records)records.append(detailBox((names[r.actor]||r.actor)+' · '+new Date(r.at*1000).toLocaleString(),r.usage));};records.addEventListener('toggle',fill);fill();target.append(records);if(!u.records.length)target.append(node('p','제공자가 보고한 사용량이 없습니다. 0으로 추정하지 않습니다.','quiet'));
}
async function loadChanges(){const jid=state.selected,d=await api(`/api/jobs/${jid}/changes`);if(jid!==state.selected)return;const t=$('changes-list');t.replaceChildren(node('p',d.attribution,'quiet'));for(const f of d.files){const wrap=node('details');wrap.append(node('summary',`${f.path} · ${f.backup?'이전 텍스트 백업 있음':'이전 백업 없음'}`));let loaded=false;wrap.addEventListener('toggle',async()=>{if(!wrap.open||loaded)return;loaded=true;try{const v=await api(`/api/jobs/${jid}/changes?path=${encodeURIComponent(f.path)}`);wrap.append(node('pre',v.diff,'diff-view'));if(v.truncated)wrap.append(node('p','비교가 길어 일부만 표시합니다.','quiet'));if(v.conflict)wrap.append(node('p','작업 이후 변경됨 — 자동 복원할 수 없습니다.','form-error'));if(v.restorable)wrap.append(button('이 파일을 이전 백업으로 복원',async()=>{if(!confirm(`${f.path}\n표시된 작업 후 버전과 현재 파일이 같은 경우에만 이전 백업으로 복원합니다. 현재 내용도 별도 보관합니다. 계속할까요?`))return;await api(`/api/jobs/${jid}/restore`,{path:f.path,expected:v.expected});await refresh();await loadChanges();}));}catch(e){wrap.append(node('p',e.message,'form-error'));}});t.append(wrap);}if(!d.files.length)t.append(node('p','기록된 변경이 없습니다. 실행 전·중단 작업은 사본이 아직 없을 수 있습니다.','quiet'));t.append(detailBox('백업·관찰 범위의 한계',d.limitations));}
async function loadEvidence(){const jid=state.selected,t=$('evidence-list');t.replaceChildren(node('p','현재 파일 버전을 확인하는 중…','quiet'));const d=await api(`/api/jobs/${jid}/evidence`);if(jid!==state.selected)return;t.replaceChildren(node('p',d.stale?'근거 파일이 변경되었거나 접근할 수 없습니다. 이전 판정을 현재 자료에 적용하지 마세요.':'기준에 포함된 파일의 현재 해시를 확인했습니다. 완독·전체 근거 확보를 뜻하지 않습니다.',d.stale?'form-error':'quiet'),node('p',d.note,'quiet'));
  for(const status of ['changed','unreadable','unchanged']){const items=d.files.filter(f=>f.status===status),box=node('details');box.append(node('summary',`${{changed:'변경됨',unreadable:'접근 불가',unchanged:'버전 일치'}[status]} ${items.length}개`));let built=false;box.addEventListener('toggle',()=>{if(box.open&&!built){built=true;for(const f of items)box.append(detailBox(f.path,{기준해시:f.sha256,현재해시:f.current,열람범위:f.coverage}));}});t.append(box);}
  t.append(detailBox('접근 점검 기록 · 부분 읽기와 실패',d.preflight),detailBox('기준에서 제외된 범위',d.limitations));
}
function handleNotification(e){if(!localStorage.getItem('claudex-notifications')||e.at<pageStarted||!('Notification'in window)||Notification.permission!=='granted')return;const terminal=e.kind==='status'&&['completed','failed','blocked','interrupted'].includes(e.status);if(e.kind!=='question'&&!terminal)return;const key='claudex-notified-'+e.id;if(sessionStorage.getItem(key))return;sessionStorage.setItem(key,'1');const n=new Notification('Claudex · '+(e.kind==='question'?'답변이 필요합니다':statusNames[e.status]),{body:'작업실에서 결과와 필요한 조치를 확인하세요.',tag:'claudex-'+e.job});n.onclick=()=>{window.focus();selectJob(e.job);n.close();};}
$('notifications').addEventListener('click',async()=>{if(!('Notification'in window)){notice('이 브라우저는 시스템 알림을 지원하지 않습니다.');return;}if(localStorage.getItem('claudex-notifications')){localStorage.removeItem('claudex-notifications');$('notifications').textContent='알림 켜기';return;}const permission=await Notification.requestPermission();if(permission==='granted'){localStorage.setItem('claudex-notifications','1');$('notifications').textContent='알림 끄기';}else notice('알림 권한이 허용되지 않았습니다. 브라우저 설정에서 변경할 수 있습니다.');});
$('notifications').textContent=localStorage.getItem('claudex-notifications')?'알림 끄기':'알림 켜기';
$('close-followup').addEventListener('click',()=>$('followup-dialog').close());
$('followup-form').addEventListener('submit',async e=>{e.preventDefault();const submit=$('submit-followup');submit.disabled=true;try{const j=await api(`/api/jobs/${state.selected}/followup`,{purpose:$('followup-purpose').value,request:$('followup-request').value,allow_edit:$('followup-edit').checked,required_files:$('followup-required').value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean)});$('followup-dialog').close();await selectJob(j.id);}catch(error){$('followup-error').textContent=error.message;}finally{submit.disabled=false;}});
$('load-changes').addEventListener('click',()=>loadChanges().catch(e=>notice(e.message)));$('load-evidence').addEventListener('click',()=>loadEvidence().catch(e=>notice(e.message)));

function openScience(){
  const jid=state.selected,job=state.detail.job,dialog=node('dialog');dialog.setAttribute('aria-label','Claude Science 연결');
  const form=node('div');dialog.append(form);form.append(node('h2','Claude Science 연결'),node('p','MCP 커넥터를 연결하면 요청 읽기·결과 반환이 자동화됩니다. Science에서 작업 시작은 직접 요청하세요. 복사·붙여넣기도 사용할 수 있습니다.','quiet'));
  const setupBox=node('div');form.append(button('MCP 연결 설정 보기',async()=>{
    const cfg=await api('/api/science-mcp/setup',{}),s=cfg.science;
    setupBox.replaceChildren(node('p','Science의 Python으로 실행하며 전용 로컬 폴더로 요청·결과를 교환합니다. 먼저 아래 경로 권한을 직접 설정한 뒤 Science를 재시작하세요.','quiet'));
    if(!s.runtime_available)setupBox.append(node('p','Science 실행 환경을 찾지 못했습니다. Science 설치·초기화를 먼저 완료하세요.','form-error'));
    for(const [label,value] of [['Name',cfg.name],['Command line',s.command_line],['Environment variables (KEY=value per line)',s.environment],['config.toml · 경로 허용',s.sandbox_config]]){
      const field=node('textarea');field.readOnly=true;field.rows=label.startsWith('config')?4:2;field.value=value;field.setAttribute('aria-label',label);setupBox.append(node('p',label),field,button(label+' 복사',()=>navigator.clipboard.writeText(value)));
    }
    setupBox.append(node('p','~/.claude-science/config.toml에 적용합니다. 기존 [sandbox]와 경로 목록이 있으면 항목을 합치고 중복 표를 만들지 마세요. 읽기는 커넥터 전용 폴더 1개, 쓰기는 전달 폴더 1개만 허용합니다. 연구 원본·앱 전체 폴더는 넣지 마세요.','quiet'),node('p','Science 설정 → Connectors → Add connector → Local command에 위 값을 입력하세요. 연결 키는 외부에 공유하지 마세요. 도구 승인은 직접 확인하며, 등록 성공과 실제 결과 전달 성공은 별개입니다.','quiet'));
  }),setupBox);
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
