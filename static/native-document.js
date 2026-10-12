'use strict';
(()=>{
function node(tag,text,cls){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;}
function button(text,action){const el=node('button',text);el.type='button';el.addEventListener('click',action);return el;}
function send(value){window.webkit?.messageHandlers.document?.postMessage(value);}
let current={};let blobURL=null;
function documentLink(label,path){
 const link=node('a',label);
 if(/^https?:\/\//i.test(path)){link.href=path;link.target='_blank';link.rel='noopener noreferrer';}
 else if(path.startsWith('#')){link.href=path;link.addEventListener('click',e=>{const target=document.getElementById('heading-'+path.slice(1));if(target){e.preventDefault();target.scrollIntoView({block:'start'});}});}
 else if(!/^[a-z][a-z0-9+.-]*:/i.test(path.replace(/:\d+(?:-\d+)?$/,''))&&!path.startsWith('//')){link.href='#';link.title='자료 열기: '+path;link.addEventListener('click',e=>{e.preventDefault();send({action:'source',job:current.job,path});});}
 else return document.createTextNode(label);
 return link;
}
function mathNode(text,display=false){
  const el=node(display?'div':'span',text,display?'math-display':'math-inline');el.title=text;
  if(window.katex&&text.length<=8000){try{el.innerHTML=katex.renderToString(text,{output:'mathml',displayMode:display,trust:false,throwOnError:true,maxExpand:1000,maxSize:20});}catch{el.textContent=text;}}
  return el;
}
function inline(parent,text,options={}){
  const regex=/(`([^`]+)`|\*\*([^*]+)\*\*|\[([^\]]+)\]\((<[^>]+>|[^\s)]+)\)|\\\((.+?)\\\)|(?<![\\\w$])\$([^\s$](?:[^$]*?[^\s$])?)\$(?![\w$]))/g;let last=0,match;
  while((match=regex.exec(text))){
    parent.append(document.createTextNode(text.slice(last,match.index)));
    if(match[2])parent.append(node('code',match[2]));
    else if(match[3]){const b=node('strong');inline(b,match[3],options);parent.append(b);}
    else if(match[4])parent.append((options.link||documentLink)(match[4],match[5].replace(/^<|>$/g,'')));
    else parent.append(mathNode(match[6]||match[7]));last=regex.lastIndex;
  }parent.append(document.createTextNode(text.slice(last)));
}
function updateTableScrollbar(frame){
 const scroll=frame.querySelector('.table-scroll'),bar=frame.querySelector('.table-scrollbar');
 bar.firstElementChild.style.width=scroll.scrollWidth+'px';
 frame.classList.toggle('is-overflowing',scroll.scrollWidth>scroll.clientWidth+1);
 bar.scrollLeft=scroll.scrollLeft;
}
window.addEventListener('resize',()=>document.querySelectorAll('.table-frame').forEach(updateTableScrollbar));
function wrapTable(table){
 const rows=Array.from(table.rows),head=rows[0];
 if(head && rows.length>1) Array.from(head.cells).forEach((cell,index)=>{
  if(cell.dataset.align) return;
  const values=rows.slice(1).map(row=>row.cells[index]?.textContent.trim() ?? '');
  if(values.every(value=>/^[+-]?(?:[$€£₩]\s*)?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*%)?$/.test(value))) {
   rows.forEach(row=>{if(row.cells[index])row.cells[index].style.textAlign='right';});
  }
 });
 const frame=node('div',undefined,'table-frame'),scroll=node('div',undefined,'table-scroll'),bar=node('div',undefined,'table-scrollbar');
 for(const el of [scroll,bar]){el.tabIndex=0;el.setAttribute('role','region');el.setAttribute('aria-label','표 · 가로 스크롤');}
 bar.append(node('div'));
 table.replaceWith(frame);scroll.append(table);frame.append(scroll,bar);
 scroll.addEventListener('scroll',()=>{bar.scrollLeft=scroll.scrollLeft;},{passive:true});
 bar.addEventListener('scroll',()=>{scroll.scrollLeft=bar.scrollLeft;},{passive:true});
 const update=()=>updateTableScrollbar(frame);
 frame.addEventListener('pointerenter',update);frame.addEventListener('focusin',update);
 requestAnimationFrame(update);
}
function markdown(text,options={}){
  const root=node('div',undefined,'report'),lines=(text||'').split('\n');let list=null,quote=null,table=null;
  for(let i=0;i<lines.length;i++){
    const line=lines[i],fence=line.match(/^\s*(`{3,}|~{3,})(.*)$/);
    if(fence){const code=node('code',''),pre=node('pre',undefined,'report-code');const chunks=[];while(++i<lines.length&&!lines[i].trim().startsWith(fence[1]))chunks.push(lines[i]);code.textContent=chunks.join('\n');pre.append(code);const group=node('div',undefined,'code-block');group.append(button('코드 복사',()=>navigator.clipboard.writeText(code.textContent)),pre);root.append(group);list=quote=table=null;continue;}
    const math=line.match(/^\s*(\$\$|\\\[)(.*)$/);
    if(math){const close=math[1]==='$$'?'$$':'\\]',parts=[];let rest=math[2],end=rest.indexOf(close);if(end>=0)parts.push(rest.slice(0,end));else{parts.push(rest);while(++i<lines.length){end=lines[i].indexOf(close);if(end>=0){parts.push(lines[i].slice(0,end));break;}parts.push(lines[i]);}}root.append(mathNode(parts.join('\n'),true));list=quote=table=null;continue;}
    if(/^\s*\|/.test(line)){
      if(/^\s*\|[\s:|\-]+\|?\s*$/.test(line)){
       if(table) line.trim().replace(/^\||\|$/g,'').split('|').forEach((part,index)=>{
        const cell=table.rows[0]?.cells[index],value=part.trim();
        if(cell && (value.startsWith(':') || value.endsWith(':'))) {
         cell.dataset.align=value.startsWith(':') && value.endsWith(':') ? 'center' : value.endsWith(':') ? 'right' : 'left';
         cell.style.textAlign=cell.dataset.align;
        }
       });
       continue;
      }
      if(!table){table=node('table');root.append(table);}const tr=node('tr');for(const [index,cell] of line.trim().replace(/^\||\|$/g,'').split('|').entries()){const td=node(table.children.length?'td':'th');const align=table.rows[0]?.cells[index]?.dataset.align;if(align)td.style.textAlign=align;inline(td,cell.trim(),options);tr.append(td);}table.append(tr);list=quote=null;continue;
    }table=null;
    const h=line.match(/^(#{1,6})\s+(.+)$/);if(h){const el=node('h'+h[1].length);inline(el,h[2],options);el.id='heading-'+h[2].trim().toLowerCase().replace(/\s+/g,'-');root.append(el);list=quote=null;continue;}
    const q=line.match(/^\s*>\s?(.*)$/);if(q){if(!quote){quote=node('blockquote');root.append(quote);}const el=node('p');inline(el,q[1],options);quote.append(el);list=null;continue;}quote=null;
    const li=line.match(/^\s*(?:([-*+])|([0-9]+)[.)])\s+(.+)$/);if(li){const type=li[2]?'ol':'ul';if(!list||list.localName!==type){list=node(type);if(type==='ol')list.start=Number(li[2]);root.append(list);}const el=node('li');inline(el,li[3],options);list.append(el);continue;}list=null;
    if(/^\s*(?:---+|\*\*\*+|___+)\s*$/.test(line)){root.append(node('hr'));continue;}
    if(line.trim()){const el=node('p');inline(el,line,options);root.append(el);}
  }
  root.querySelectorAll('table').forEach(wrapTable);return root;
}

window.WorkbenchDocument={markdown};
if(!document.getElementById('native-document'))return;
window.__nativeErrors=[];window.addEventListener('error',e=>window.__nativeErrors.push(e.message));
window.renderNativeDocument=value=>{
 current=value||{};const target=document.getElementById('native-document');target.replaceChildren();
 if(blobURL){URL.revokeObjectURL(blobURL);blobURL=null;}
 if(current.base64){
  const bytes=Uint8Array.from(atob(current.base64),c=>c.charCodeAt(0));const blob=new Blob([bytes],{type:current.mime||'application/octet-stream'});blobURL=URL.createObjectURL(blob);
  if(current.mime==='application/pdf'){const frame=node('iframe');frame.title=current.name||'PDF 문서';frame.src=blobURL;target.append(frame);}
  else if((current.mime||'').startsWith('image/')){const image=node('img');image.alt=current.name||'문서 이미지';image.src=blobURL;target.append(image);}
  else if(current.mime==='text/html'){
   const frame=node('iframe');frame.title=current.name||'정적 HTML 문서';frame.setAttribute('sandbox','');
   frame.srcdoc=`<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">`+new TextDecoder().decode(bytes);target.append(frame);
  }else target.append(node('p','이 형식은 미리보기 또는 다운로드로 확인하세요.'));
 }else if(current.kind==='text'){
  const text=(current.text||'').slice(0,200000),pre=node('pre');
  if(current.line){text.split('\n').forEach((line,i)=>{const row=node('span',line+'\n');if(i+1===Number(current.line))row.className='source-line';pre.append(row);});}else pre.textContent=text;
  target.append(pre);if((current.text||'').length>200000)target.prepend(node('p','앞 200,000자만 표시합니다. 전체 내용은 다운로드하세요.'));
 }else{target.append(markdown(current.text||''));}
 if(current.truncated)target.prepend(node('p','앞 200,000자만 표시합니다. 전체 내용은 다운로드하세요.'));
 if(current.search){const query=String(current.search).toLocaleLowerCase();const walker=document.createTreeWalker(target,NodeFilter.SHOW_TEXT);const nodes=[];while(walker.nextNode())nodes.push(walker.currentNode);for(const text of nodes){let value=text.nodeValue,index=value.toLocaleLowerCase().indexOf(query);if(index<0)continue;const fragment=document.createDocumentFragment();while(index>=0){fragment.append(document.createTextNode(value.slice(0,index)));fragment.append(node('mark',value.slice(index,index+query.length),'search-hit'));value=value.slice(index+query.length);index=value.toLocaleLowerCase().indexOf(query);}fragment.append(document.createTextNode(value));text.replaceWith(fragment);}}
 requestAnimationFrame(()=>target.querySelector('.source-line,.search-hit')?.scrollIntoView({block:'center'}));
 send({action:'rendered',job:current.job});
};
window.nativePrintDocument=(text,mode,name)=>{
 const report=markdown(text);report.querySelectorAll('button').forEach(b=>b.remove());
 const doc=document.implementation.createHTMLDocument('Claudex 보고서');doc.documentElement.lang='ko';
 const meta=doc.createElement('meta');meta.httpEquiv='Content-Security-Policy';meta.content=`default-src 'none'; style-src ${location.origin}; base-uri 'none'; form-action 'none'`;
 const css=doc.createElement('link');css.rel='stylesheet';css.href=location.origin+'/print.css';doc.head.append(meta,css);doc.body.append(report);
 send({action:'print',mode,name,html:'<!doctype html>'+doc.documentElement.outerHTML});
};
const read=key=>{try{return JSON.parse(localStorage.getItem(key)||'null')}catch{return null}};
send({action:'migration',preferences:{compose:read('claudex-compose'),projects:read('claudex-project-profiles'),drafts:read('claudex-drafts'),selected:sessionStorage.getItem('claudex-selected'),instructions:Object.fromEntries(Object.keys(sessionStorage).filter(k=>k.startsWith('instruction:')).map(k=>[k.slice(12),sessionStorage.getItem(k)]))}});
send({action:'ready'});
})();
