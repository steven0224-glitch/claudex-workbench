import {LiquidGlass} from './liquidglass.js';

// One WebGL context per visible layer. Only decorative pixels enter the renderer;
// real text, controls, project material and form values remain native DOM.
const reduced=matchMedia('(prefers-reduced-transparency: reduce), (prefers-contrast: more), (forced-colors: active)');
const reading='.main-column,.context-rail';
// Keep the same surfaces across tab changes; transient controls use their native glass style.
const controls='.topbar,.sidebar';
const layers=[];
function layer(host,dialog=false){
  const scene=document.createElement('div');scene.className='glass-scene';scene.setAttribute('aria-hidden','true');
  const backdrop=document.createElement('canvas');scene.append(backdrop);host.prepend(scene);
  let renderer=null,signature='',busy=false,again=false,disposed=false;
  let surfaces=[];
  function paint(){
    const w=scene.clientWidth,h=scene.clientHeight,d=Math.min(devicePixelRatio||1,1.5);
    backdrop.width=Math.ceil(w*d);backdrop.height=Math.ceil(h*d);
    const c=backdrop.getContext('2d');c.scale(d,d);
    const gradient=c.createLinearGradient(0,0,w,h);gradient.addColorStop(0,'#faf4e9');gradient.addColorStop(.5,'#dcebee');gradient.addColorStop(1,'#b5d2df');c.fillStyle=gradient;c.fillRect(0,0,w,h);
    renderer?.markChanged(backdrop);
  }
  async function sync(){
    if(disposed)return;if(busy){again=true;return;}
    const visible=(!dialog||host.open)&&!reduced.matches;
    const candidates=visible?[...host.querySelectorAll(dialog?'#job-form,.dialog-footer,.primary,.icon-button':reading+','+controls)].filter(el=>!el.closest('dialog')||dialog).filter(el=>{const r=el.getBoundingClientRect();return r.width>0&&r.height>0}):[];
    // Bound rendering cost; content panes are intentionally viewport-clipped.
    const targets=candidates.slice(0,24);
    const key=targets.map(el=>{if(!el.dataset.glassKey)el.dataset.glassKey=String(++layer.key);return el.dataset.glassKey}).join(',');
    if(key!==signature||(!renderer&&targets.length)){
      busy=true;renderer?.destroy();renderer=null;
      surfaces.forEach(({el,proxy})=>{el.classList.remove('webgl-surface');proxy.remove()});surfaces=[];signature=key;
      for(const el of targets){const proxy=document.createElement('div');proxy.className='glass-proxy';const frosted=el.matches(reading)||dialog;
        proxy.classList.toggle('glass-frosted',frosted);
        const radius=parseFloat(getComputedStyle(el.id==="job-form"?host:el).borderRadius)||0;proxy.style.borderRadius=radius+'px';
        proxy.dataset.config=JSON.stringify({floating:false,button:false,refraction:frosted?.22:.62,blurAmount:frosted?.3:.04,chromAberration:.012,fresnel:0,specular:0,edgeHighlight:0,cornerRadius:radius,zRadius:frosted?12:18,shadowOpacity:0});scene.append(proxy);surfaces.push({el,proxy});}
      position();paint();
      try{if(targets.length){renderer=await LiquidGlass.init({root:scene,glassElements:surfaces.map(s=>s.proxy)});if(disposed){renderer.destroy();return;}surfaces.forEach(s=>s.el.classList.add('webgl-surface'));host.dataset.glassRenderer='webgl';host.dataset.glassBuilds=String(Number(host.dataset.glassBuilds||0)+1);}}
      catch(error){host.dataset.glassRenderer='fallback';console.warn('Glass renderer unavailable; using readable fallback.',error);surfaces.forEach(s=>s.proxy.hidden=true);}
      finally{busy=false;if(again){again=false;schedule()}}
    }else position();
  }
  function position(){const base=scene.getBoundingClientRect();for(const {el,proxy} of surfaces){const r=el.id==="job-form"?base:el.getBoundingClientRect();const top=Math.max(r.top,base.top),bottom=Math.min(r.bottom,base.bottom);const box=[r.left-base.left,top-base.top,r.width,Math.max(0,bottom-top)].join(',');if(proxy.dataset.box===box)continue;proxy.dataset.box=box;proxy.style.left=(r.left-base.left)+'px';proxy.style.top=(top-base.top)+'px';proxy.style.width=r.width+'px';proxy.style.height=Math.max(0,bottom-top)+'px';}}
  let scrollFrame=0;function onScroll(){if(scrollFrame||busy||disposed)return;scrollFrame=requestAnimationFrame(()=>{scrollFrame=0;position()})} let timer;function schedule(){clearTimeout(timer);timer=setTimeout(sync,100)}
  const observer=new MutationObserver(records=>{if(records.some(r=>!scene.contains(r.target)&&r.attributeName!=='class'&&r.attributeName!=='data-glass-key'&&r.attributeName!=='data-glass-renderer'))schedule()});
  observer.observe(host,{subtree:true,childList:true,attributes:true,attributeFilter:['hidden','open','aria-selected','style']});
  const resize=()=>{paint();schedule()};window.addEventListener('resize',resize);window.addEventListener('scroll',onScroll,true);reduced.addEventListener('change',schedule);document.addEventListener('visibilitychange',schedule);
  paint();schedule();
  return()=>{disposed=true;clearTimeout(timer);cancelAnimationFrame(scrollFrame);observer.disconnect();window.removeEventListener('resize',resize);window.removeEventListener('scroll',onScroll,true);reduced.removeEventListener('change',schedule);document.removeEventListener('visibilitychange',schedule);renderer?.destroy();surfaces.forEach(s=>s.el.classList.remove('webgl-surface'));scene.remove()};
}
layer.key=0;
layers.push(layer(document.body));
layers.push(layer(document.querySelector('#compose'),true));
window.addEventListener('pagehide',()=>layers.forEach(dispose=>dispose()));
