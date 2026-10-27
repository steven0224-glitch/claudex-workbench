'use strict';
const $ = id => document.getElementById(id);
// Status lines: busy text shimmers, settled text swaps in (transitions.dev 15 shimmer-text, 04 text-states-swap).
// Same gate as the panel animation: pointer input and no reduced-motion preference.
function setStatus(el,text,busy=false){
  if(el.textContent===text&&el.classList.contains('t-shimmer')===busy)return;
  clearTimeout(el._swapTimer);el.classList.add('t-text-swap');el.classList.remove('is-exit');
  const apply=()=>{el.textContent=text;el.dataset.text=text;el.classList.toggle('t-shimmer',busy);};
  if(busy||!el.textContent||motionPreference.matches||document.documentElement.dataset.input!=='pointer')return apply();
  el.classList.add('is-exit');
  el._swapTimer=setTimeout(()=>{apply();el.classList.remove('is-exit');el.classList.add('is-enter-start');void el.offsetHeight;el.classList.remove('is-enter-start');},150);
}
const state = {token:sessionStorage.getItem('claudex-session') || '', selected:null, jobs:[], detail:null, view:'timeline', after:0, drafts:readDrafts(), refreshTimer:null};
const statusNames = {queued:'대기 중',running:'진행 중',waiting:'답변 기다림',stopping:'중단 처리 중',interrupted:'중단됨',completed:'완료',blocked:'확인 필요',failed:'실행 실패'};
const phaseNames = {queued:'차례를 기다립니다',baseline:'기존 상태 확인',plan:'계획 작성',plan_review:'계획 검토',work:'작업 진행',final_review:'최종 검토',compact:'컨텍스트 압축',done:'결과 전달'};
const names = {claude:'Claude',codex:'Codex',host:'Workbench'};
const researchRequest = '제공한 자료를 비판적으로 검토해줘. 핵심 주장, 근거, 한계와 다음 확인 사항을 정리하고 출처를 남겨줘. 자료가 부족하면 먼저 질문하고 원본은 보존해줘.';
function node(tag, text, cls) {const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;}
function notice(text) {$('notice').textContent=text;$('notice').hidden=!text;}
async function api(path, body) {
  const response=await fetch(path,{method:body===undefined?'GET':'POST',headers:{Authorization:'Bearer '+state.token,...(body===undefined?{}:{'Content-Type':'application/json'})},body:body===undefined?undefined:JSON.stringify(body)});
  const data=await response.json();if(!response.ok)throw Object.assign(new Error(data.error || '요청을 처리하지 못했습니다.'),{data,status:response.status});return data;
}
function reportLink(label,path){
  const link=node('a',label),jid=state.selected;
  if(/^https?:\/\//i.test(path)){link.href=path;link.target='_blank';link.rel='noopener noreferrer';}
  else if(path.startsWith('#')){link.href=path;link.addEventListener('click',e=>{const id=path.slice(1);const target=link.closest('.report')?.querySelector('#'+CSS.escape('heading-'+id));if(target){e.preventDefault();target.scrollIntoView({block:'start'});}});}
  else if(!/^[a-z][a-z0-9+.-]*:/i.test(path.replace(/:\d+(?:-\d+)?$/,''))&&!path.startsWith('//')){
    link.href='#';link.addEventListener('click',async e=>{e.preventDefault();const source=link.closest('[data-source-job]')?.dataset.sourceJob||jid;if(source!==state.selected){link.closest('dialog')?.close();await selectJob(source);}await openSource(source,path);});link.title='자료 열기: '+path;
  }else return document.createTextNode(label);
  return link;
}
function markdown(text){return window.WorkbenchDocument.markdown(text,{link:reportLink});}
function detailBox(title,value){const details=node('details',undefined,'tool-detail');details.append(node('summary',title),node('pre',typeof value==='string'?value:JSON.stringify(value,null,2)));return details;}
function quotaText(p,s){if(!s||s.level==='unknown')return `${names[p]} 한도 정보 없음`;const parts=s.windows.map(w=>`${w.window} ${w.status==='rejected'?'소진':w.used_pct==null?'?':w.used_pct+'%'}`);const at=s.binding?.resets_at&&new Date(s.binding.resets_at*1000),reset=at?` · 리셋 ${at.getMonth()+1}/${at.getDate()} ${String(at.getHours()).padStart(2,'0')}:${String(at.getMinutes()).padStart(2,'0')}`:'';return `${names[p]} ${parts.join(' · ')}${reset}${s.level==='rejected'?' (소진)':s.level==='warning'?' (경고)':''}`;}
function renderQuotaHint(){const q=state.quota,hint=$('quota-hint');if(!q||!hint)return;const known=['claude','codex'].filter(p=>q[p]&&q[p].level!=='unknown');if(!known.length){hint.textContent='한도 정보 없음 · 작업을 한 번 실행하면 제공자 보고값이 표시됩니다.';hint.classList.remove('warn');return;}const mins=Math.round((Date.now()/1000-Math.min(...known.map(p=>q[p].seen_at||0)))/60);let text='한도 사용량: '+known.map(p=>quotaText(p,q[p])).join(' / ')+` (${mins<60?mins+'분':Math.round(mins/60)+'시간'} 전 기준)`;if(q.suggest)text+=` · 한도 기준 추천: ${names[q.suggest]} (참고용, 자동 전환 없음)`;hint.textContent=text;const lead=$('lead').value;hint.classList.toggle('warn',lead!=='auto'&&['warning','rejected'].includes(q[lead]?.level));}
function weeklyQuota(s,now=Date.now()/1000,key='7d'){const w=Array.isArray(s?.windows)?s.windows.find(w=>w?.window===key):null;if(!w||typeof w.used_pct!=='number'||!Number.isFinite(w.used_pct)||(w.resets_at&&w.resets_at<=now))return null;return {...w,remaining:Math.max(0,Math.min(100,100-w.used_pct))};}
function renderWeeklyQuota(){
  const target=$('weekly-quota');if(!target)return;target.replaceChildren();
  const time=t=>new Date(t*1000).toLocaleString('ko-KR',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});
  for(const [p,key,label] of [['claude','5h','Claude · 5시간'],['claude','7d','Claude · 주간'],['claude','7d-fable','Fable · 주간'],['codex','7d','Codex · 주간']]){
    const w=weeklyQuota(state.quota?.[p],Date.now()/1000,key),row=node('div',undefined,'quota-tile'),ring=node('div',undefined,'quota-donut'),text=w?`${Math.round(w.remaining)}%`:'—';
    ring.style.setProperty('--used',w?100-w.remaining:0);ring.classList.toggle('unknown',!w);ring.classList.toggle('warning',!!w&&w.remaining<=30&&w.remaining>10);ring.classList.toggle('critical',!!w&&w.remaining<=10);
    ring.setAttribute('role','img');ring.setAttribute('aria-label',`${label}: ${w?text+' 남음, '+Math.round(100-w.remaining)+'% 사용':'조회 정보 없음'}`);
    ring.append(node('strong',text),node('small',w?'남음':'미확인'));
    row.append(node('strong',label,'quota-title'),ring,node('small',w?.resets_at?'리셋 '+time(w.resets_at):'리셋 시각 미확인','quiet'));
    row.title=w?.seen_at?'마지막 확인 '+time(w.seen_at):'제공자 보고값을 아직 받지 못했습니다.';target.append(row);
  }
}
function renderProviderStatus(providers){
  const target=$('providers');target.replaceChildren();
  for(const provider of ['claude','codex']){
    const installed=providers?.[provider],status=installed===true?'설치됨':installed===false?'없음':'미확인';
    const card=node('div',undefined,'provider-status');card.dataset.state=installed===true?'ready':installed===false?'missing':'unknown';
    card.title=names[provider]+' CLI '+status+' · 로그인 및 API 연결 상태는 별도입니다.';
    card.append(modelAvatar(provider),node('strong',names[provider]),node('span',status,'provider-state'));target.append(card);
  }
}
function updateJobs(data){state.jobs=data.jobs;state.quota=data.quota;renderQuotaHint();renderWeeklyQuota();$('job-count').textContent=state.jobs.length;$('limit').value=String(data.limit);renderProviderStatus(data.providers);renderJobList();document.title=(data.questions.length?`(${data.questions.length}) 답변 필요 · `:'')+'Claudex Workbench';}
let refreshPromise=null, refreshAgain=false;
async function refresh(){
  if(!state.token)return;
  if(refreshPromise){refreshAgain=true;await refreshPromise;return refresh();}
  refreshPromise=(async()=>{
    try{
      const data=await api('/api/jobs?summary=1');connectionFailures=0;updateJobs(data);pruneDrafts(data.questions);
      if(!state.selected){$('welcome').hidden=false;$('job-view').hidden=true;return;}
      const selected=state.selected,previous=state.detail?.job.id===selected?state.detail:null;
      const after=previous?.events.at(-1)?.id||0;
      const detail=await api('/api/jobs/'+selected+'?paged=1&after='+after+'&version='+encodeURIComponent(previous?.version||''));
      if(selected!==state.selected){refreshAgain=true;return;}
      const changed=detail.version!==previous?.version||detail.events.length>0;
      state.detail={...previous,...detail,events:mergeEvents(previous?.events||[],detail.events),has_older:previous?previous.has_older:detail.has_older};
      if(changed)renderJob();else refreshWorkflow();
      if(detail.has_newer)refreshAgain=true;
    }catch(error){if(error.status===403)authenticationExpired();else{connectionFailed();if(!state.refreshTimer)state.refreshTimer=setTimeout(()=>{state.refreshTimer=null;refresh().catch(()=>{});},retryDelay(connectionFailures));}throw error;}
  })();
  try{await refreshPromise;}finally{refreshPromise=null;if(refreshAgain){refreshAgain=false;scheduleRefresh();}}
}
function scheduleRefresh(){if(state.refreshTimer)return;state.refreshTimer=setTimeout(()=>{state.refreshTimer=null;refresh().catch(()=>{});},500);}
async function selectJob(id){if(state.selected!==id)state.detail=null;state.selected=id;state.view='timeline';clearArtifactPreview();workflowKey='';$('resume-tier').value='orchestrated';$('resume-approval').value='scoped';$('changes-list').replaceChildren();$('evidence-list').replaceChildren();sessionStorage.setItem('claudex-selected',id);$('sidebar').classList.remove('open');$('menu').setAttribute('aria-expanded','false');await refresh();if(state.searchMatches?.has(id))showSearchMatch(state.searchMatches.get(id));}
function renderJob(){const d=state.detail,j=d.job;$('execution-summary').textContent=executionSummary(j);$('welcome').hidden=true;$('pairing').hidden=true;$('job-view').hidden=false;$('job-title').textContent=j.title;$('job-type').textContent=j.kind==='code'?'개발':j.kind==='document'?'문서':'조사·연구';$('project-path').textContent=j.project;$('job-status').textContent=statusNames[j.status]||j.status;$('job-status').dataset.status=j.status;$('phase').textContent=phaseNames[j.phase]||j.phase;const reviewer=j.lead==='claude'?'codex':'claude';$('lead-label').textContent=(names[j.lead]||j.lead)+' · 주 담당';$('lead-label').dataset.provider=j.lead;$('reviewer-label').textContent=names[reviewer]+(j.review==='none'?' · 필요 시 검토':' · 독립 검토');$('reviewer-label').dataset.provider=reviewer;$('stop').hidden=['completed','blocked','failed','interrupted'].includes(j.status);const reviewLimit=j.final_review_limit??2,capped=(j.final_review_count??0)>=reviewLimit;const recoverable=j.extension_pending||j.pending_final_review?.verdict?.verdict==='APPROVED';$('resume').hidden=!['blocked','failed','interrupted'].includes(j.status)||(capped&&!recoverable)||j.review_stalled;$('extend-review').hidden=!d.extend_available;$('compact').hidden=!(j.lead==='codex'&&j.session_id&&['blocked','failed','interrupted'].includes(j.status));$('review-budget').textContent=j.review==='none'?'':`최종 검토 ${j.final_review_count??0}/${reviewLimit}회`;renderJobControls();$('resume-approval-row').hidden=$('resume').hidden&&$('extend-review').hidden;$('original-request').textContent=j.request;$('policy').textContent=(j.kind==='code'?'원본 프로젝트에서 수정합니다.':'제공된 자료로 검토합니다. 새 문헌이 필요하면 먼저 질문합니다. '+(j.allow_edit?'원본 편집을 허용했습니다.':'원본 연구 기록을 보존합니다.'))+' 검토 범위: '+({none:'담당자 검증',final:'최종 검토',full:'계획 + 최종 검토'}[j.review]||j.review);if(j.error)notice(j.error);else notice('');renderGuidance(d);renderParticipants(j,d.events);renderStages(j,d.events);renderInstructions(j);renderRuntimeEnvironment(d.events);compactTimeline(d.events);renderIfChanged('result-body',[j.id,j.result],()=>{$('result-body').replaceChildren(j.result?markdown(j.result):node('p','완성된 결과가 여기에 표시됩니다.','quiet'));});renderIfChanged('review-history',[j.id,d.events.filter(e=>e.kind==='review')],()=>renderReviews(d.events));renderQuestions(d.questions);renderIfChanged('artifacts',[j.id,d.artifacts],()=>renderArtifacts(d.artifacts));setView(state.view);refreshWorkflow();}
function renderReviews(events){const pane=$('review-history');pane.replaceChildren();for(const event of events.filter(e=>e.kind==='review')){const value=event.review,card=remembered(node('details',undefined,'review-card'),state.selected+':review:'+event.id);card.append(node('summary',(names[event.actor]||event.actor)+' · '+value.verdict+' · '+new Date(event.at*1000).toLocaleString()));card.dataset.verdict=value.verdict;card.append(node('h3',(names[event.actor]||event.actor)+'의 검토'),node('span',value.verdict,'verdict'),node('p',value.summary));for(const finding of value.findings||[]){const details=node('details');details.append(node('summary',`${finding.id} · ${finding.severity} · ${finding.path||''}`),node('p',finding.evidence),node('p',finding.fix));card.append(details);}for(const [key,label] of [['coverage','확인한 범위'],['limitations','검토의 한계']]){const section=node('details');section.append(node('summary',label));const ul=node('ul');for(const item of value[key]||[])ul.append(node('li',item));section.append(ul);card.append(section);}pane.append(card);}if(!pane.children.length)pane.append(node('p','독립 검토의 지적·확인 범위·한계가 여기에 표시됩니다.','quiet'));}
function inputField(form,label,key,schema,draft){const wrap=node('label',label);let input;if(schema?.type==='boolean'){input=node('input');input.type='checkbox';input.checked=!!draft[key];}else if(schema?.enum){input=node('select');input.append(new Option('선택하세요',''));for(const option of schema.enum)input.append(new Option(String(option),String(option)));input.value=draft[key]??'';}else{input=node('input');input.type=schema?.type==='number'||schema?.type==='integer'?'number':(schema?.isSecret||schema?.format==='password'||schema?.writeOnly)?'password':'text';input.value=draft[key]??'';}input.addEventListener('input',()=>{draft[key]=input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.value;});wrap.append(input);form.append(wrap);return input;}
let questionKey='';
function renderQuestions(questions){$('question-section').hidden=!questions.length;document.querySelector('.question-link').hidden=!questions.length;const nextKey=JSON.stringify(questions);if(nextKey===questionKey)return;questionKey=nextKey;$('question-count').textContent=questions.length;const target=$('questions');target.replaceChildren();if(!questions.length){target.append(node('p','지금 답할 질문이 없습니다.','quiet'));return;}for(const q of questions){const draft=state.drafts[q.id]||(state.drafts[q.id]={text:'',values:{}}),form=node('form',undefined,'question-card');form.append(node('h3',q.message));if(q.explanation)form.append(node('p',q.explanation,'quiet'));if(q.details)form.append(detailBox('요청 내용 확인',q.details));if(q.question_type==='input'){
  const textarea=node('textarea');textarea.rows=3;textarea.required=true;textarea.setAttribute('aria-label','답변');textarea.placeholder='답변이나 자료 위치를 입력하세요.';textarea.value=draft.text;
  textarea.addEventListener('input',()=>draft.text=textarea.value);
  if(q.isSecret){const input=node('input');input.type='password';input.required=true;input.autocomplete='off';input.value=draft.text;input.setAttribute('aria-label','비공개 답변');input.addEventListener('input',()=>draft.text=input.value);form.append(input);}
  else{choiceOptions(form,q.options||[],textarea,value=>draft.text=value);form.append(textarea);}
}else if(q.question_type==='questions'){
  for(const question of q.questions||[]){const key=question.id||question.question,field=node('fieldset',undefined,'question-field');field.append(node('legend',question.question));
    const input=inputField(field,'직접 입력',key,{isSecret:question.isSecret},draft.values);input.setAttribute('aria-label',question.question);input.required=true;
    if(!question.isSecret)choiceOptions(field,(question.options||[]).map(o=>({label:o.label,description:o.description})),input,value=>draft.values[key]=value);
    form.append(field);
  }
}else if(q.question_type==='form'){for(const [key,schema] of Object.entries(q.schema?.properties||{}))inputField(form,schema.title||schema.description||key,key,schema,draft.values);}
  const approve=node('button',q.question_type==='approval'||q.question_type==='form'?'이번 요청 허용':'답변 전달','primary');approve.type='submit';form.append(approve);const err=node('p','','form-error');form.append(err);let answering=false;async function answer(approved){if(answering)return;answering=true;const controls=[...form.querySelectorAll('button,input,textarea,select')];controls.forEach(c=>c.disabled=true);try{await api(`/api/jobs/${q.job}/answer`,{question:q.id,answer:{text:draft.text,values:draft.values,approved}});delete state.drafts[q.id];saveDrafts();await refresh();}catch(error){err.textContent=error.message;}finally{answering=false;controls.forEach(c=>c.disabled=false);}}form.addEventListener('submit',event=>{event.preventDefault();answer(true);});if(q.question_type==='approval'||q.question_type==='form'){const deny=node('button','허용하지 않기','secondary');deny.type='button';deny.addEventListener('click',()=>answer(false));form.append(deny);}target.append(form);}}
function renderArtifacts(files){const target=$('artifacts'),jid=state.selected;target.replaceChildren();
  for(const file of files){const row=node('div',undefined,'artifact-row'),open=node('button',undefined,'artifact'),label=node('span',file),ext=node('span',file.split('.').at(-1).slice(0,6).toUpperCase(),'file-type');
    open.type='button';open.append(ext,label);open.title=file+' 미리보기';open.addEventListener('click',()=>openArtifact(jid,file));
    const download=node('button','↓','artifact-download');download.type='button';download.setAttribute('aria-label',file+' 다운로드');download.addEventListener('click',()=>downloadArtifact(jid,file).catch(e=>notice(e.message)));
    row.append(open,download);target.append(row);
  }
  if(!files.length)target.append(node('p','생성된 파일이 여기에 모입니다.','quiet'));
}
const motionPreference=matchMedia('(prefers-reduced-motion: reduce)');
let displayedView='',panelAnimation=null;
document.addEventListener('pointerdown',()=>{document.documentElement.dataset.input='pointer';},true);
document.addEventListener('keydown',()=>{document.documentElement.dataset.input='keyboard';panelAnimation?.cancel();},true);
motionPreference.addEventListener('change',()=>panelAnimation?.cancel());
function setView(view){
  if(!['result','review','changes','timeline'].includes(view))return;
  const key=state.selected+':'+view,changed=key!==displayedView;
  state.view=view;
  for(const name of ['result','review','changes','timeline']){
    const panel=$(name);panel.hidden=name!==view;panel.tabIndex=0;panel.setAttribute('aria-labelledby','tab-'+name);
  }
  for(const tab of document.querySelectorAll('[data-view]')){
    const active=tab.dataset.view===view;tab.id='tab-'+tab.dataset.view;
    tab.setAttribute('aria-controls',tab.dataset.view);tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;
  }
  positionTabIndicator();
  if(changed){
    panelAnimation?.cancel();
    if(displayedView&&!motionPreference.matches&&document.documentElement.dataset.input==='pointer'){
      panelAnimation=$(view).animate([{opacity:.4,transform:'translateY(4px)'},{opacity:1,transform:'translateY(0)'}],{duration:180,easing:'cubic-bezier(.23,1,.32,1)'});
    }
    displayedView=key;
  }
}
document.querySelector('.tabs').addEventListener('keydown',event=>{
  const tabs=[...document.querySelectorAll('[data-view]')],index=tabs.indexOf(document.activeElement);
  if(index<0||!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
  event.preventDefault();
  const next=event.key==='Home'?0:event.key==='End'?tabs.length-1:(index+(event.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;
  tabs[next].focus();setView(tabs[next].dataset.view);
});
function closeSidebar(returnFocus=false){
  if(!$('sidebar').classList.contains('open'))return;
  $('sidebar').classList.remove('open');$('menu').setAttribute('aria-expanded','false');
  if(returnFocus)$('menu').focus();
}
document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!document.querySelector('dialog[open]'))closeSidebar(true);});
document.addEventListener('click',event=>{if(!event.target.closest('#sidebar,#menu'))closeSidebar();});
document.addEventListener('focusin',event=>{if(matchMedia('(max-width:600px)').matches&&!event.target.closest('#sidebar,#menu'))closeSidebar();});
function readExecution(){
  const model=$('codex-model').value.trim();
  const aliases=new Map([['astra','gpt-6-astra'],['sol','gpt-6.1-sol'],['luna','gpt-6-luna']]);
  return {tier:$('tier').value,claude:{model:$('claude-model').value.trim(),effort:$('claude-effort').value},codex:{model:aliases.get(model.toLowerCase())||model,effort:$('codex-effort').value},subagents:$('subagents').checked};
}
function setupModelPickers(){
  const pickers=[];
  for(const provider of ['claude','codex']){
    const input=$(provider+'-model'),wrapper=input.parentElement,menu=node('div',undefined,'model-options');
    menu.id=provider+'-options';menu.hidden=true;menu.setAttribute('role','group');menu.setAttribute('aria-label',names[provider]+' 모델 후보');
    input.setAttribute('aria-controls',menu.id);
    for(const option of $(provider+'-models').options){
      const button=node('button',option.value);button.type='button';
      button.addEventListener('click',()=>{input.value=option.value;input.dispatchEvent(new Event('input',{bubbles:true}));input.focus();menu.hidden=true;});
      menu.append(button);
    }
    wrapper.append(menu);input.removeAttribute('list');pickers.push(menu);
    const open=()=>{for(const other of pickers)other.hidden=other!==menu;};
    wrapper.addEventListener('pointerenter',event=>{if(event.pointerType==='mouse')open();});
    wrapper.addEventListener('pointerleave',()=>{if(!wrapper.contains(document.activeElement))menu.hidden=true;});
    wrapper.addEventListener('focusin',open);
    wrapper.addEventListener('focusout',event=>{if(!wrapper.contains(event.relatedTarget))menu.hidden=true;});
    input.addEventListener('click',open);
    wrapper.addEventListener('keydown',event=>{
      if(event.key==='Escape'&&!menu.hidden){event.preventDefault();event.stopPropagation();input.focus();menu.hidden=true;}
      if(event.key==='ArrowDown'||event.key==='ArrowUp'){
        event.preventDefault();open();const buttons=Array.from(menu.children),index=buttons.indexOf(document.activeElement);
        buttons[index<0?(event.key==='ArrowDown'?0:buttons.length-1):(index+(event.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length].focus();
      }
    });
  }
}
function executionSummary(job){const settings=job.execution||{};return (settings.tier==='orchestrated'?'스킬 기반 자동 분담 · 지휘자 설정 · ':`작업 티어 ${settings.tier||'기존 설정'} · `)+(job.approval_mode==='scoped'?'범위 내 자동 진행':'매번 확인')+' · '+['claude','codex'].map(p=>`${names[p]}: ${settings[p]?.model||'CLI 기본값'} / ${settings[p]?.effort||'CLI 기본 노력'}`).join(' · ')+` · 서브에이전트 ${settings.subagents?(settings.tier==='orchestrated'?'허용 (단계당 6회·동시 2개)':'허용 (단계당 2회)'):'끔'}`;}
function compose(example=false){$('form-error').textContent='';if(example){if(!canReplaceRequest(researchRequest))return;$('request').value=researchRequest;$('kind').value='research';}if(!$('project').value)$('project').value=sessionStorage.getItem('claudex-project')||'';$('compose').showModal();$('request').focus();saveComposer();}
function authenticationExpired(){state.token='';sessionStorage.removeItem('claudex-session');$('pairing').hidden=false;$('job-view').hidden=true;$('welcome').hidden=true;$('connection').textContent='화면 연결 필요';$('connection-dot').className='';}
let streaming=false;
async function stream(){
  if(streaming)return;streaming=true;
  try{while(state.token){
    try{
      const response=await fetch('/api/events?after='+state.after,{headers:{Authorization:'Bearer '+state.token}});
      if(response.status===403){authenticationExpired();break;}
      if(!response.ok)throw new Error('연결을 다시 확인하고 있습니다.');
      connectionFailures=0;$('connection').textContent='작업실 연결됨';$('connection-dot').className='online';
      const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';
      try{while(state.token){
        const {value,done}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});let newline;
        while((newline=buffer.indexOf('\n'))>=0){const text=buffer.slice(0,newline);buffer=buffer.slice(newline+1);if(!text)continue;
          const event=JSON.parse(text);if(event.id){state.after=event.id;handleNotification(event);if(event.kind==='paired')notice(event.text);scheduleRefresh();}
        }
      }}finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
      await new Promise(resolve=>setTimeout(resolve,250));
    }catch(error){connectionFailed();await new Promise(resolve=>setTimeout(resolve,retryDelay(connectionFailures)));}
  }}finally{streaming=false;}
}
let booting=false,bootRetry=null;let connectionFailures=0;
function retryDelay(failures){return Math.min(30000,1000*2**Math.min(failures,5));}
function connectionFailed(){connectionFailures++;$('connection').textContent='다시 연결하는 중';$('connection-dot').className='';notice('서버에 연결하지 못했습니다. Dock에서 작업실을 다시 열거나 환경·백업 메뉴의 진단을 확인하세요.');}
async function boot(){
  if(booting)return;booting=true;clearTimeout(bootRetry);
  const params=new URLSearchParams(location.hash.slice(1)),nonce=params.get('pair');
  try{
    if(nonce){
      const response=await api('/api/pair',{nonce});state.token=response.token;sessionStorage.setItem('claudex-session',state.token);
      history.replaceState(null,'',location.pathname);
    }
    if(!state.token){authenticationExpired();return;}
    const data=await api('/api/jobs?summary=1');connectionFailures=0;updateJobs(data);
    const prior=state.selected||sessionStorage.getItem('claudex-selected');state.selected=data.jobs.some(j=>j.id===prior)?prior:data.jobs.find(j=>!j.archived)?.id||null;
    await refresh();$('pairing').hidden=true;stream();
  }catch(error){
    if(error.status===403||(nonce&&error.status===400)){history.replaceState(null,'',location.pathname);authenticationExpired();$('pair-error').textContent=error.message;}
    else{notice('연결을 다시 시도합니다. 작성 중인 내용은 유지됩니다.');$('connection').textContent='다시 연결하는 중';connectionFailed();bootRetry=setTimeout(boot,retryDelay(connectionFailures));}
  }finally{booting=false;}
}
$('new-job').addEventListener('click',()=>state.token?compose():notice('먼저 이 Mac에서 앱 화면을 연결하세요.'));$('welcome-new').addEventListener('click',()=>compose());$('research-example').addEventListener('click',()=>compose(true));$('close-compose').addEventListener('click',()=>$('compose').close());$('menu').addEventListener('click',()=>{$('sidebar').classList.toggle('open');$('menu').setAttribute('aria-expanded',String($('sidebar').classList.contains('open')));});document.querySelectorAll('[data-view]').forEach(tab=>tab.addEventListener('click',()=>setView(tab.dataset.view)));$('reopen').addEventListener('click',async()=>{try{await api('/api/reopen',{});$('pair-error').textContent='새로 열린 앱 화면에서 계속하세요.';}catch(error){$('pair-error').textContent=error.message;}});$('limit').addEventListener('change',async()=>{try{await api('/api/settings',{limit:Number($('limit').value)});}catch(error){notice(error.message);}});
$('lead').addEventListener('change',renderQuotaHint);
$('tier').addEventListener('change',()=>{const tier=$('tier').value,profiles={orchestrated:['fable','high','gpt-6-astra','high',true],basic:['claude-sonnet-5-5','medium','gpt-6.1-sol','low',false],standard:['claude-opus-5-5','medium','gpt-6.1-sol','medium',true],deep:['fable','high','gpt-6-astra','high',true]},p=profiles[tier];$('claude-model').value=p[0];$('claude-effort').value=p[1];$('codex-model').value=p[2];$('codex-effort').value=p[3];$('subagents').checked=p[4];$('tier-help').textContent={orchestrated:'Fable·Astra가 스킬에 따라 작업을 나누고, 하위 작업마다 모델과 추론 수준을 선택합니다.',basic:'기본: Claude Sonnet 5.5와 Codex Sol 6.1을 사용합니다. 단순 작업에서는 초반 위임을 생략합니다.',standard:'일반: Claude Opus 5.5와 Codex Sol 6.1이 초반 분석을 분담하고, 주 담당자가 통합한 뒤 상대가 독립 검토합니다. 위임은 읽기 전용입니다.',deep:'심층: 명시적으로 선택한 작업에 Fable과 Astra를 사용합니다. 초반 분석 분담과 독립 검토가 적용됩니다.'}[tier];});
$('job-form').addEventListener('submit',async event=>{event.preventDefault();if($('submit-job').disabled)return;$('submit-job').disabled=true;$('form-error').textContent='';try{const body={request:$('request').value,project:$('project').value,kind:$('kind').value,lead:$('lead').value,review:$('review-mode').value,allow_edit:$('allow-edit').checked,approval_mode:$('approval-mode').value,execution:readExecution(),limits:{minutes:Number($('budget-minutes').value),calls:Number($('budget-calls').value)},required_files:$('required-files').value.split(/\r?\n/).map(p=>p.trim()).filter(Boolean)};let job;try{job=await api('/api/jobs',body);}catch(error){if(!error.data?.quota_warning||!confirm(error.message+'\n\n그래도 시작할까요?'))throw error;job=await api('/api/jobs',{...body,acknowledge_quota:true});}sessionStorage.setItem('claudex-project',$('project').value);$('compose').close();$('request').value='';$('required-files').value='';saveComposer();await selectJob(job.id);}catch(error){$('form-error').textContent=error.message;}finally{$('submit-job').disabled=false;}});
const pendingJobActions=new Map();
const jobActionLabels={stop:['중단','중단 요청 중…'],resume:['이어서 실행','실행 요청 중…'],'extend-review':['보완·재검토','재검토 요청 중…'],compact:['컨텍스트 압축','압축 요청 중…']};
function renderJobControls(){
  const pending=pendingJobActions.get(state.selected),job=state.detail?.job;
  for(const [action,labels] of Object.entries(jobActionLabels)){
    const control=$(action),busy=pending===action;
    control.disabled=!!pending||(action==='stop'&&job?.id===state.selected&&job.status==='stopping');
    control.textContent=labels[busy?1:0];
    if(busy)control.setAttribute('aria-busy','true');else control.removeAttribute('aria-busy');
  }
  for(const id of ['resume-tier','resume-approval'])$(id).disabled=!!pending;
}
for(const action of Object.keys(jobActionLabels))$(action).addEventListener('click',async()=>{
  const jid=state.selected;
  if(!jid||pendingJobActions.has(jid)||$(action).disabled)return;
  pendingJobActions.set(jid,action);renderJobControls();
  try{
    await api(`/api/jobs/${jid}/${action}`,action==='stop'||action==='compact'?{}:{approval_mode:$('resume-approval').value,execution:{tier:$('resume-tier').value}});
    if(state.selected===jid)await refresh();
  }catch(error){if(state.selected===jid)notice(error.message);}
  finally{pendingJobActions.delete(jid);renderJobControls();}
});
setupModelPickers();
window.addEventListener('DOMContentLoaded',()=>{setupWorkspaceTools();setupFileSelection();boot();});

$('quota-refresh').addEventListener('click',async()=>{
  const button=$('quota-refresh'),status=$('quota-refresh-status');button.disabled=true;button.setAttribute('aria-busy','true');status.hidden=true;
  try{const data=await api('/api/quota/refresh',{});state.quota=data.quota;renderWeeklyQuota();renderQuotaHint();
    status.textContent=data.busy?'사용량을 갱신 중입니다.':data.failed?.length?data.failed.map(p=>names[p]).join(' · ')+' 조회 실패 · 이전 값 유지':'';status.hidden=!status.textContent;
  }catch(error){status.textContent=error.message;status.hidden=false;}finally{button.disabled=false;button.removeAttribute('aria-busy');}
});

// Personal preferences stay in this browser; execution credentials are never copied.
function readLocal(key,fallback){
  try{const value=JSON.parse(localStorage.getItem(key)||'null');return value&&typeof value==='object'&&!Array.isArray(value)?value:fallback;}catch{return fallback;}
}
function readDrafts(){
  const result={};for(const [key,value] of Object.entries(readLocal('claudex-drafts',{}))){
    if(!value||typeof value!=='object'||Array.isArray(value))continue;
    if(key.startsWith('finding:')){if(['pending','accept','reject','defer'].includes(value.decision)&&typeof value.reason==='string')result[key]=value;}
    else if(key.startsWith('limits:'))result[key]=value;
    else if(typeof value.text==='string'&&value.values&&typeof value.values==='object'&&!Array.isArray(value.values))result[key]=value;
  }return result;
}
function writeLocal(key,value){
  try{localStorage.setItem(key,JSON.stringify(value));return true;}
  catch{notice('브라우저 저장 공간을 사용할 수 없습니다. 페이지를 닫기 전에 작성 내용을 복사하세요.');return false;}
}
const composeFields=['request','project','kind','lead','review-mode','approval-mode','tier','claude-model','claude-effort','codex-model','codex-effort','subagents','allow-edit','required-files','budget-minutes','budget-calls'];
function composerValues(){return Object.fromEntries(composeFields.map(id=>[id,$(id).type==='checkbox'?$(id).checked:$(id).value]));}
function applyComposer(values){
  for(const id of composeFields){if(!Object.hasOwn(values,id))continue;const el=$(id),v=values[id];
    if(el.type==='checkbox'){if(typeof v==='boolean')el.checked=v;}
    else if(typeof v==='string'&&v.length<=200000){
      if(el.tagName==='SELECT'&&![...el.options].some(o=>o.value===v))el.add(new Option(v,v));
      el.value=v;
    }
  }
  renderQuotaHint();
}
function saveComposer(){
  if(writeLocal('claudex-compose',composerValues()))setStatus($('draft-status'),'이 브라우저에 초안 저장됨 · 시작 버튼을 눌러야 실행됩니다.');
}
function saveDrafts(){
  const safe={};
  for(const [key,value] of Object.entries(state.drafts))if(key.startsWith('finding:')||key.startsWith('limits:'))safe[key]=value;
  // Preserve other jobs' saved answers, then overwrite only visible, non-secret fields.
  const previous=readLocal('claudex-drafts',{});
  for(const [key,value] of Object.entries(previous))if(state.drafts[key]&&!key.startsWith('finding:')&&!key.startsWith('limits:'))safe[key]=value;
  for(const q of state.detail?.questions||[]){
    const draft=state.drafts[q.id];delete safe[q.id];if(!draft)continue;
    if(q.question_type==='input'&&!q.isSecret)safe[q.id]={text:draft.text||'',values:{}};
    if(q.question_type==='questions'){
      const values={};for(const field of q.questions||[]){const key=field.id||field.question;if(!field.isSecret&&Object.hasOwn(draft.values||{},key))values[key]=draft.values[key];}
      safe[q.id]={text:'',values};
    }
  }
  writeLocal('claudex-drafts',safe);
}
function pruneDrafts(questions){
  const ids=new Set(questions.map(q=>q.id));let changed=false;
  for(const key of Object.keys(state.drafts))if(!key.startsWith('finding:')&&!key.startsWith('limits:')&&!ids.has(key)){delete state.drafts[key];changed=true;}
  if(changed)saveDrafts();
}
function canReplaceRequest(next){return !$('request').value.trim()||$('request').value===next||confirm('작성 중인 요청을 바꿀까요? 현재 요청을 먼저 복사해 두세요.');}
function profileValues(){const values=composerValues();for(const key of ['request','allow-edit','approval-mode'])delete values[key];return values;}
function renderSavedProjects(){
  const target=$('saved-projects');target.replaceChildren();
  for(const path of Object.keys(readLocal('claudex-project-profiles',{})).sort())target.append(new Option(path,path));
}
function cloneJob(){
  const j=state.detail.job;if(!canReplaceRequest(j.request))return;
  applyComposer({'request':j.request,'project':j.project,'kind':j.kind,'lead':j.lead,'review-mode':j.review,
    'tier':j.execution?.tier||'basic','claude-model':j.execution?.claude?.model||'','claude-effort':j.execution?.claude?.effort||'medium',
    'codex-model':j.execution?.codex?.model||'','codex-effort':j.execution?.codex?.effort||'medium','subagents':!!j.execution?.subagents,
    'allow-edit':false,'required-files':(j.required_files||[]).join('\n'),'budget-minutes':String(j.limits?.minutes??60),'budget-calls':String(j.limits?.calls??12)});
  compose();setStatus($('draft-status'),'기존 요청·설정을 복사했습니다. 연구·문서 원본 편집 허용은 꺼져 있습니다. 내용을 확인한 뒤 시작하세요.');
}
function renderJobList(){
  const filter=$('project-filter'),paths=[...new Set(state.jobs.map(j=>j.project))].sort(),pathSignature=JSON.stringify(paths);
  if(filter.dataset.signature!==pathSignature){const old=filter.value;filter.replaceChildren(new Option('모든 프로젝트',''),...paths.map(p=>new Option(p.split('/').filter(Boolean).at(-1)||p,p)));if(paths.includes(old))filter.value=old;filter.dataset.signature=pathSignature;}
  const query=$('job-search').value.trim().toLocaleLowerCase(),status=$('status-filter').value,archive=$('archive-filter').value;
  const jobs=state.jobs.filter(j=>(archive==='all'||Boolean(j.archived)===(archive==='archived'))&&(!filter.value||j.project===filter.value)&&(!status||j.status===status)&&(!query||(j.title+' '+j.project).toLocaleLowerCase().includes(query)||state.searchMatches?.has(j.id)));
  $('filter-count').textContent=`${jobs.length} / ${state.jobs.length}개 작업`;
  const list=$('job-list'),signature=JSON.stringify([state.selected,jobs.map(j=>[j.id,j.title,j.project,j.status,j.lead,j.archived,state.searchMatches?.get(j.id)?.snippet])]);
  if(list.dataset.signature===signature)return;list.dataset.signature=signature;list.replaceChildren();
  for(const job of jobs){const control=node('button',undefined,'job-item'+(job.id===state.selected?' selected':''));control.setAttribute('aria-current',String(job.id===state.selected));control.title=job.project;control.append(node('strong',job.title));const small=node('small');small.append(node('span',undefined,'job-dot '+job.status),document.createTextNode((names[job.lead]||job.lead)+' · '+(statusNames[job.status]||job.status)));control.append(small);const match=state.searchMatches?.get(job.id);if(match)control.append(node('small',match.snippet,'search-snippet'));control.addEventListener('click',()=>selectJob(job.id).catch(e=>notice(e.message)));list.append(control);}
  if(!jobs.length)list.append(node('p','조건에 맞는 작업이 없습니다.','quiet'));
}
function renderIfChanged(id,value,render){const el=$(id),key=JSON.stringify(value);if(el.dataset.renderKey===key)return;render();el.dataset.renderKey=key;}
function mergeEvents(a,b){return [...new Map([...a,...b].map(e=>[e.id,e])).values()].sort((x,y)=>x.id-y.id);}
async function loadOlder(){
  const jid=state.selected,before=state.detail.events[0]?.id;if(!before)return;
  const page=await api(`/api/jobs/${jid}/history?before=${before}`);if(state.selected!==jid)return;
  state.detail.events=mergeEvents(page.events,state.detail.events);state.detail.has_older=page.has_older;renderJob();
}
function renderGuidance(detail){
  const target=$('job-guidance'),g=detail.guidance||{},job=detail.job;
  $('archive-job').textContent=job.archived?'보관 해제':'작업 보관';$('archive-job').disabled=!job.archived&&!['completed','failed','blocked','interrupted'].includes(job.status);
  renderIfChanged('job-guidance',[job.id,g,detail.extend_available],()=>{
    target.hidden=!g.text;target.replaceChildren();if(!g.text)return;target.append(node('p',g.text));
    const actions={blocking:['기다리는 작업 보기',()=>selectJob(g.job)],questions:['질문으로 이동',()=>{const input=$('questions').querySelector('textarea,input,button');input?.focus();$('questions').scrollIntoView({block:'center'});}],clone:['새 작업 준비',cloneJob],review:['검토 지적 보기',()=>setView('review')]};
    if(actions[g.action])target.append(button(...actions[g.action]));
    if(g.action==='recovery'){
      target.append(button('기록 확인',()=>setView('timeline')));
      if(!$('resume').hidden)target.append(button('이어서 실행 설정',()=>{$('resume').focus();$('resume-approval-row').scrollIntoView({block:'center'});}));
      else if(detail.extend_available)target.append(button('추가 검토 설정',()=>{$('extend-review').focus();}));
      else target.append(button('새 작업 준비',cloneJob));
    }
  });
}
async function downloadBundle(format){
  const jid=state.selected,response=await fetch(`/api/jobs/${jid}/export?format=${format}`,{headers:{Authorization:'Bearer '+state.token}});
  if(!response.ok)throw new Error('내보내기에 실패했습니다. 연결 상태를 확인하세요.');
  const url=URL.createObjectURL(await response.blob()),a=node('a');a.href=url;a.download=`claudex-${jid.slice(0,8)}.${format}`;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function setupWorkspaceTools(){
  applyComposer(readLocal('claudex-compose',{}));renderSavedProjects();
  setStatus($('draft-status'),'초안과 설정은 이 브라우저에 저장됩니다. 승인 양식·비밀 입력은 저장하지 않습니다.');
  $('draft-tools').append(button('초안 삭제',()=>{
    if(!confirm('작성 중인 새 요청과 저장된 답변 초안을 삭제할까요? 등록된 작업은 유지됩니다.'))return;
    state.drafts={};writeLocal('claudex-drafts',{});$('job-form').reset();saveComposer();questionKey='';if(state.detail)renderQuestions(state.detail.questions);
  }));
  $('project-tools').append(button('이 폴더 설정 저장',()=>{
    const path=$('project').value.trim();if(!path.startsWith('/'))throw new Error('폴더의 절대 경로를 입력하세요.');
    const profiles=readLocal('claudex-project-profiles',{});profiles[path]=profileValues();profiles[path].project=path;
    if(writeLocal('claudex-project-profiles',profiles)){setStatus($('draft-status'),'이 폴더의 모델·검토·필수 자료·실행 한도를 저장했습니다.');renderSavedProjects();}
  }),button('설정 불러오기',()=>{
    const profile=readLocal('claudex-project-profiles',{})[$('project').value.trim()];if(!profile)throw new Error('이 폴더의 저장된 설정이 없습니다.');
    applyComposer({...profile,'allow-edit':false});saveComposer();setStatus($('draft-status'),'폴더 설정을 불러왔습니다. 연구·문서 원본 편집 허용은 꺼져 있습니다.');
  }),button('저장 설정 삭제',()=>{
    const profiles=readLocal('claudex-project-profiles',{});delete profiles[$('project').value.trim()];writeLocal('claudex-project-profiles',profiles);renderSavedProjects();setStatus($('draft-status'),'해당 폴더의 저장 설정을 삭제했습니다.');
  }));
  const archive=button('작업 보관',async()=>{
    const jid=state.selected;await api(`/api/jobs/${jid}/archive`,{archived:!state.detail.job.archived});await refresh();
  });archive.id='archive-job';
  $('workspace-actions').append(button('복제하여 새 작업',cloneJob),archive,button('Markdown 내보내기',()=>downloadBundle('md')),button('결과 묶음 ZIP',()=>downloadBundle('zip')),button('PDF 저장',()=>printReport('pdf')),button('인쇄',()=>printReport('print')));
  for(const id of ['job-search','project-filter','status-filter','archive-filter'])$(id).addEventListener(id==='job-search'?'input':'change',renderJobList);
  for(const name of ['input','change'])$('job-form').addEventListener(name,saveComposer);
  for(const name of ['input','change','click'])document.addEventListener(name,e=>{if(e.target.closest('#questions,#finding-decisions,#usage-panel'))saveDrafts();});
}


// Kobra-style choices keep free entry and never submit merely on selection.
function choiceOptions(parent,options,input,save){
  if(!options.length)return;const group=node('div',undefined,'question-options');group.setAttribute('role','group');group.setAttribute('aria-label','답변 선택지');
  const buttons=[];
  const sync=()=>buttons.forEach(([b,value])=>b.setAttribute('aria-pressed',String(input.value===value)));
  for(const option of options){const value=typeof option==='string'?option:option.label;if(typeof value!=='string')continue;const b=node('button',undefined,'question-option');b.type='button';b.append(node('span',value));if(option.description)b.append(node('small',option.description));
    b.addEventListener('click',()=>{input.value=value;save(value);sync();input.dispatchEvent(new Event('input',{bubbles:true}));});buttons.push([b,value]);group.append(b);
  }
  input.addEventListener('input',sync);parent.append(group);sync();
}
function positionTabIndicator(){
  const tabs=document.querySelector('.tabs'),active=tabs.querySelector('[aria-selected=true]'),indicator=tabs.querySelector('.tab-indicator');if(!active||!indicator)return;
  indicator.style.width=active.offsetWidth+'px';indicator.style.transform=`translateX(${active.offsetLeft-4}px)`;
}
new ResizeObserver(positionTabIndicator).observe(document.querySelector('.tabs'));


let reportPreparing=false;
async function printReport(mode='print'){
  const jid=state.selected;if(!jid||reportPreparing)return;reportPreparing=true;
  try{
    const response=await fetch(`/api/jobs/${jid}/export?format=md`,{headers:{Authorization:'Bearer '+state.token}});
    if(!response.ok)throw new Error('보고서를 읽지 못했습니다. 앱 연결을 확인하세요.');
    const report=markdown(await response.text());report.querySelectorAll('button').forEach(b=>b.remove());
    const doc=document.implementation.createHTMLDocument(state.detail?.job.title||'Claudex 보고서');doc.documentElement.lang='ko';
    const charset=doc.createElement('meta');charset.setAttribute('charset','utf-8');
    const policy=doc.createElement('meta');policy.httpEquiv='Content-Security-Policy';policy.content=`default-src 'none'; style-src ${location.origin}; base-uri 'none'; form-action 'none'`;
    const css=doc.createElement('link');css.rel='stylesheet';css.href=location.origin+'/print.css';doc.head.prepend(charset,policy);doc.head.append(css);doc.body.append(report);
    const html='<!doctype html>'+doc.documentElement.outerHTML,name=`claudex-${jid.slice(0,8)}.pdf`;
    if(nativeSend({action:'report',mode,name,html}))return;
    const frame=node('iframe');frame.title='보고서 인쇄';frame.className='print-frame';frame.srcdoc=html;
    frame.addEventListener('load',()=>{frame.contentWindow.focus();frame.contentWindow.print();setTimeout(()=>frame.remove(),60000);},{once:true});document.body.append(frame);
    if(mode==='pdf')notice('인쇄 창에서 PDF로 저장을 선택하세요.');
  }finally{reportPreparing=false;}
}
let workbenchComposing=false;
document.addEventListener("compositionstart",()=>workbenchComposing=true);document.addEventListener("compositionend",()=>workbenchComposing=false);
window.workbenchShortcut=function(action){
  if(!state.token)return;
  const dialog=document.querySelector('dialog[open]');
  if(action==='new'){if(!dialog)compose();else if(dialog.id==='compose')$('request').focus();}
  else if(action==='search'&&!dialog){$('sidebar').classList.add('open');$('menu').setAttribute('aria-expanded','true');$('job-search').focus();$('job-search').select();}
  else if(action==='submit'&&!workbenchComposing){
    const form=dialog?.querySelector('form')||document.activeElement?.closest('form');
    if(form&&form.getClientRects().length&&['job-form','followup-form','instruction-form'].includes(form.id)&&!form.querySelector('button[type=submit]:disabled'))form.requestSubmit();
  }else if(action==='print'&&!dialog)printReport().catch(e=>notice(e.message));
};
document.addEventListener('keydown',e=>{
  if(!e.metaKey||e.ctrlKey||e.altKey||e.shiftKey||e.isComposing||e.repeat)return;
  const action={n:'new',f:'search',Enter:'submit',p:'print'}[e.key];
  if(action){e.preventDefault();window.workbenchShortcut(action);}
});
$('new-job').setAttribute('aria-keyshortcuts','Meta+N');$('new-job').title='새 작업 · ⌘N';
$('job-search').setAttribute('aria-keyshortcuts','Meta+F');$('job-search').title='작업 검색 · ⌘F';
$('submit-job').setAttribute('aria-keyshortcuts','Meta+Enter');$('submit-job').title='작업 시작 · ⌘↵';
