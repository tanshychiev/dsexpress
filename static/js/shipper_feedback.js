/* Play the bundled generated scanner effects; no network audio service at runtime. */
(() => {
  'use strict';
  const script = document.currentScript;
  if (!script) return;
  const urls = {success:script.dataset.success,error:script.dataset.error};
  let enabled=true, ctx=null, buffers={}, loaded=false;
  try { enabled=localStorage.getItem('ds_shipper_sounds')!=='off'; } catch (_) {}
  const fallback = {};
  for(const key of Object.keys(urls)){fallback[key]=new Audio(urls[key]);fallback[key].preload='auto';}
  async function unlock(){
    if(!enabled)return;
    try {
      const AC=window.AudioContext||window.webkitAudioContext;
      if(!AC)return;
      ctx=ctx||new AC();
      if(ctx.state==='suspended')await ctx.resume();
      if(!loaded){
        loaded=true;
        await Promise.all(Object.keys(urls).map(async k=>{
          const r=await fetch(urls[k],{credentials:'same-origin'});
          if(r.ok) buffers[k]=await ctx.decodeAudioData(await r.arrayBuffer());
        }));
      }
    } catch (_) {}
  }
  async function play(kind){
    if(!enabled)return;
    try {
      if(ctx&&ctx.state==='running'&&buffers[kind]){
        const source=ctx.createBufferSource();source.buffer=buffers[kind];
        source.connect(ctx.destination);source.start();
      } else if(fallback[kind]) {
        fallback[kind].currentTime=0;await fallback[kind].play();
      }
    } catch (_) {}
    try {navigator.vibrate?.(kind==='error'?[90,50,90]:45);}catch(_){}
  }
  function setup(){
    if(!document.body.classList.contains('ds-rider-modern'))return;
    document.querySelectorAll('[data-scan-sound]').forEach(el=>{
      el.checked=enabled;
      el.addEventListener('change',()=>{enabled=el.checked;try{localStorage.setItem('ds_shipper_sounds',enabled?'on':'off');}catch(_){}if(enabled)unlock()});
    });
    // The user's first scan/tap/keyboard interaction unlocks audio on mobile.
    document.addEventListener('pointerdown',unlock,{passive:true});
    document.addEventListener('keydown',unlock,{passive:true});
    const entry=document.getElementById('ds-support-entry');
    const host=document.querySelector('body>main');
    if(entry&&host)host.appendChild(entry);
  }
  window.DSScanFeedback={unlock,play};
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',setup);else setup();
})();
