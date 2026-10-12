'use strict';
let searchSequence=0,searchTimer;
$('job-search').addEventListener('input',()=>{
  clearTimeout(searchTimer);const query=$('job-search').value.trim(),seq=++searchSequence;state.searchMatches=new Map();
  if(!query){renderJobList();return;}
  searchTimer=setTimeout(async()=>{try{const data=await api('/api/search?q='+encodeURIComponent(query));if(seq!==searchSequence)return;state.searchMatches=new Map(data.matches.map(m=>[m.id,m]));renderJobList();}catch(e){notice(e.message);}},250);
});
function showSearchMatch(match){
  const view=match.field==='review'?'review':match.field==='request'?'result':'result';setView(view);
  if(match.field==='request'){const fold=$('original-request').closest('details');fold.open=true;}
  if(match.field==='review')for(const d of $('review').querySelectorAll('details'))d.open=true;
  const root=match.field==='request'?$('original-request'):$(view),query=$('job-search').value.trim();if(!query)return;
  for(const mark of root.querySelectorAll('mark.search-hit'))mark.replaceWith(document.createTextNode(mark.textContent));root.normalize();
  const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT),nodes=[];let current;
  while((current=walker.nextNode()))if(!['BUTTON','SCRIPT','STYLE'].includes(current.parentElement.tagName))nodes.push(current);
  let first=null;for(const text of nodes){const pos=text.textContent.toLocaleLowerCase().indexOf(query.toLocaleLowerCase());if(pos<0)continue;const range=document.createRange();range.setStart(text,pos);range.setEnd(text,pos+query.length);const mark=node('mark',undefined,'search-hit');range.surroundContents(mark);first??=mark;}
  first?.scrollIntoView({block:'center',behavior:motionPreference.matches?'instant':'smooth'});
}
async function listBackups(){
 const data=await api('/api/maintenance'),target=$('backup-list');target.replaceChildren();
 for(const b of data.backups){const row=node('div',undefined,'backup-row');row.append(node('span',`${b.name} · ${Math.round(b.bytes/1024)} KB`),button('내용 확인·복구',async()=>{
  const info=await api('/api/backup/inspect',{name:b.name});$('maintenance-status').textContent=`작업 ${info.jobs}개 · 파일 ${info.files}개 · ${new Date(info.created*1000).toLocaleString()}`;
  if(!confirm(`이 백업의 작업 ${info.jobs}개·파일 ${info.files}개로 현재 작업실을 복구할까요? 현재 상태는 별도 백업하고, 미처리 질문은 만료됩니다. 외부 프로젝트 원본은 바꾸지 않습니다.`))return;
  const result=await api('/api/backup/restore',{name:b.name});state.after=0;state.detail=null;state.selected=null;state.searchMatches=new Map();
  if(result.preferences.compose)writeLocal('claudex-compose',result.preferences.compose);if(result.preferences.projects)writeLocal('claudex-project-profiles',result.preferences.projects);
  applyComposer(readLocal('claudex-compose',{}));renderSavedProjects();$('maintenance-status').textContent='복구했습니다. 이전 상태 백업: '+result.safety_backup;await boot();await Promise.all([listBackups(),loadStorage()]);
 }));target.append(row);}
 if(!data.backups.length)target.append(node('p','아직 백업이 없습니다.','quiet'));
}
$('maintenance-open').addEventListener('click',()=>{$('maintenance-dialog').showModal();Promise.all([listBackups(),loadStorage()]).catch(e=>$('maintenance-status').textContent=e.message);});
$('maintenance-close').addEventListener('click',()=>$('maintenance-dialog').close());
$('backup-create').addEventListener('click',async()=>{const b=$('backup-create');b.disabled=true;try{const result=await api('/api/backup',{preferences:{compose:readLocal('claudex-compose',{}),projects:readLocal('claudex-project-profiles',{})}});$('maintenance-status').textContent='저장 위치: '+result.path;await Promise.all([listBackups(),loadStorage()]);}catch(e){$('maintenance-status').textContent=e.message;}finally{b.disabled=false;}});
$('environment-check').addEventListener('click',async()=>{const b=$('environment-check');b.disabled=true;$('maintenance-status').textContent='환경을 확인하는 중…';try{const data=await api('/api/diagnostics?project='+encodeURIComponent($('project').value.trim()||state.detail?.job.project||'')),target=$('diagnostic-checks');target.replaceChildren();for(const check of data.checks)target.append(node('p',`${{ok:'✓',error:'✕',unknown:'?'}[check.state]} ${check.name}: ${check.detail}`,check.state==='error'?'form-error':'quiet'));$('maintenance-status').textContent=data.note;}catch(e){$('maintenance-status').textContent=e.message;}finally{b.disabled=false;}});


function storageBytes(n){return new Intl.NumberFormat('ko-KR',{maximumFractionDigits:1}).format(n/(n>=1073741824?1073741824:n>=1048576?1048576:n>=1024?1024:1))+' '+(n>=1073741824?'GB':n>=1048576?'MB':n>=1024?'KB':'B');}
let storagePlan=null,storageBusy=false,storageSequence=0;
function selectedStorage(){return [...$('storage-candidates').querySelectorAll('input:checked')].map(c=>c.value);}
function invalidateStorage(){storageSequence++;storagePlan=null;$('storage-plan').hidden=true;$('storage-plan').replaceChildren();$('storage-preview').disabled=storageBusy||!selectedStorage().length;}
async function loadStorage(){
  $('storage-status').textContent='저장 공간을 확인하는 중…';storageBusy=true;invalidateStorage();
  try{
    const data=await api('/api/storage');storageBusy=data.busy;
    $('storage-status').textContent=`로컬 전체 ${storageBytes(data.bytes)} · 백업 ${storageBytes(data.backups)}`+(data.busy?' · 진행·대기 작업이 끝난 뒤 정리할 수 있습니다.':'');
    $('storage-preserved').textContent=data.preserved;const target=$('storage-usage');target.replaceChildren();
    const table=node('table'),head=node('thead'),hr=node('tr');for(const text of ['작업','전체','산출물','오류 로그'])hr.append(node('th',text));head.append(hr);table.append(head);const body=node('tbody');
    for(const job of data.jobs){const row=node('tr');for(const value of [job.title,storageBytes(job.bytes),storageBytes(job.artifacts),storageBytes(job.logs)])row.append(node('td',value));body.append(row);}table.append(body);target.append(table);
    const candidates=$('storage-candidates');candidates.replaceChildren();
    for(const item of data.candidates){const label=node('label',undefined,'storage-choice'),check=node('input');check.type='checkbox';check.value=item.id;check.disabled=data.busy;check.addEventListener('change',invalidateStorage);label.append(check,node('span',item.label+' · '+storageBytes(item.bytes)));candidates.append(label);}
    if(!data.candidates.length)candidates.append(node('p','정리할 오래된 로그·백업이 없습니다.','quiet'));
    invalidateStorage();
  }catch(e){$('storage-status').textContent=e.message;throw e;}
}
$('storage-refresh').addEventListener('click',()=>loadStorage().catch(e=>notice(e.message)));
$('storage-preview').addEventListener('click',async()=>{
  const b=$('storage-preview'),seq=storageSequence;b.disabled=true;
  try{
    const plan=await api('/api/storage/preview',{selected:selectedStorage()});if(seq!==storageSequence)return;storagePlan=plan;const target=$('storage-plan');target.replaceChildren();target.hidden=false;
    target.append(node('h4',`휴지통으로 이동할 ${plan.files.length}개 항목 · ${storageBytes(plan.bytes)}`));const list=node('ul');for(const f of plan.files)list.append(node('li',f.path+' · '+storageBytes(f.bytes)));target.append(list,node('p',plan.preserved,'quiet'));
    const clean=button('선택 항목을 휴지통으로 이동',async()=>{
      if(storagePlan!==plan||!confirm(`확인한 ${plan.files.length}개 항목을 Mac 휴지통으로 이동할까요? (${storageBytes(plan.bytes)})
필요하면 Finder 휴지통에서 되돌릴 수 있습니다.`))return;
      clean.disabled=true;
      try{const result=await api('/api/storage/cleanup',{selected:plan.selected,fingerprint:plan.fingerprint});await Promise.all([loadStorage(),listBackups()]);$('storage-status').textContent=`${result.moved}개 항목을 휴지통으로 이동했습니다.`+(result.error?' '+result.error:'');}
      catch(e){storagePlan=null;await loadStorage().catch(()=>{});$('storage-status').textContent=e.message;}
    });target.append(clean);
  }catch(e){$('storage-status').textContent=e.message;}finally{b.disabled=storageBusy||!selectedStorage().length;}
});
