'use strict';
let workflowKey='', workflowData=null;
const paneState=new Map(), pageStarted=Date.now()/1000;
function button(text,action,cls='secondary'){const b=node('button',text,cls);b.type='button';b.addEventListener('click',async()=>{b.disabled=true;try{await action();}catch(e){notice(e.message);}finally{b.disabled=false;}});return b;}
function remembered(details,key){details.open=paneState.get(key)||false;details.addEventListener('toggle',()=>paneState.set(key,details.open));return details;}
function compactTimeline(events){
  const target=$('timeline');const signature=state.selected+':'+(events.at(-1)?.id||0);
  if(target.dataset.signature===signature)return;target.dataset.signature=signature;target.replaceChildren();
  const groups=[];
  for(const e of events){
    if(['status','result','usage','environment','rate_limit'].includes(e.kind))continue;
    const category=['tool','tool_result','hook','diagnostic','session'].includes(e.kind)?'도구·실행 기록':({message:'진행 메시지',question:'사용자 질문',review:'검토 결과',failure:'실행 실패'}[e.kind]||'작업 정보');
    const key=(e.actor||'host')+':'+(e.subagent_id||'')+':'+category,prior=groups.at(-1);
    if(prior?.key===key)prior.items.push(e);else groups.push({key,category,items:[e]});
  }
  function renderGroup(g){const d=remembered(node('details',undefined,'event-group'),state.selected+':event:'+g.items[0].id);const last=g.items.at(-1);d.append(node('summary',`${names[last.actor]||'Workbench'}${last.subagent_id?' · 하위 작업':''} · ${g.category} ${g.items.length}개 · ${new Date(last.at*1000).toLocaleTimeString('ko-KR',{hour:'2-digit',minute:'2-digit'})}`));
    let built=false;const fill=()=>{if(!d.open||built)return;built=true;for(const e of g.items){const content=e.text||e.message||e.error||e.review?.summary;d.append(content?markdown(content):detailBox(e.name||e.kind,e.input??e.content??e.item??e.event??e));}};d.addEventListener('toggle',fill);fill();return d;}
  if(groups.length>10){const older=remembered(node('details',undefined,'event-group'),state.selected+':older');older.append(node('summary',`이전 기록 ${groups.length-10}묶음 보기`));let built=false;const fill=()=>{if(older.open&&!built){built=true;for(const g of groups.slice(0,-10))older.append(renderGroup(g));}};older.addEventListener('toggle',fill);fill();target.append(older);}
  for(const g of groups.slice(-10))target.append(renderGroup(g));
  if(!groups.length)target.append(node('p','실제 작업 기록이 생기면 여기에 묶어서 표시됩니다.','quiet'));
}
async function refreshWorkflow(force=false){
  if(!state.detail)return;const job=state.detail.job,jid=job.id,key=jid+':'+job.updated+':'+(state.detail.events.at(-1)?.id||0);
  if(!force&&key===workflowKey)return;workflowKey=key;
  try{const d=await api(`/api/jobs/${jid}/workflow`);if(state.selected!==jid||workflowKey!==key)return;workflowData=d;renderFlow(d);renderDecisions(d);renderUsage(d.usage);}catch(e){workflowKey='';notice(e.message);}
}
function renderFlow(data){const target=$('workflow-summary');target.replaceChildren();target.append(node('h2','작업 흐름'));if(data.parent)target.append(button('이전 작업으로',()=>selectJob(data.parent)));
  for(const child of data.children){target.append(button(`${{fix:'수정',supplement:'보완 검토',recheck:'재검수',science:'Science → Claude 종합 → Codex 검토'}[child.kind]||'후속'} · ${statusNames[child.status]} · ${child.title}`,()=>selectJob(child.id),'flow-link'));}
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
  const setupBox=node('div');form.append(button('MCP 연결 설정 보기',async()=>{const cfg=await api('/api/science-mcp/setup',{});setupBox.replaceChildren(node('p','Science 설정 → Connectors → Add connector → Local command. 아래 값을 입력하세요. 환경변수에는 제한된 전달용 키가 포함됩니다. 외부에 공유하지 마세요.','quiet'));for(const [label,value] of [['Name',cfg.name],['Command',cfg.command],['Arguments (JSON)',JSON.stringify(cfg.args)],['Environment (JSON)',JSON.stringify(cfg.env,null,2)]]){const field=node('textarea');field.readOnly=true;field.rows=label.startsWith('Environment')?4:2;field.value=value;field.setAttribute('aria-label',label);setupBox.append(node('p',label),field,button(label+' 복사',()=>navigator.clipboard.writeText(value)));}setupBox.append(node('p','Science 샌드박스에서 프로그램·파일 또는 로컬 연결 허용이 필요할 수 있습니다. 권한 요청은 직접 확인하세요.','quiet'));}),setupBox);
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
