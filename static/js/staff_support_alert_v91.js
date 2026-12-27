(() => {
  const banner=document.getElementById('ds-office-alert');
  if(!banner)return;
  let running=false,previous=null;
  async function poll(){
    if(running)return;running=true;
    try{
      const r=await fetch(banner.dataset.url,{cache:'no-store',credentials:'same-origin'});if(!r.ok)return;
      const d=await r.json();
      document.querySelectorAll('[data-ds-support-count]').forEach(el=>el.textContent=d.open?'('+d.open+')':'');
      banner.hidden=!d.open;
      banner.querySelector('.ds-office-alert-count').textContent=d.open||0;
      const latest=d.latest_report;
      banner.querySelector('.ds-office-note').textContent=latest?[latest.shipper,latest.tracking,latest.reason].filter(Boolean).join(' · '):'';
      if(previous!==null&&d.open>previous){
        // Status remains visible until office resolves the cases.
        banner.querySelector('strong').setAttribute('aria-live','assertive');
      }
      previous=d.open;
    }catch(_){}finally{running=false;}
  }
  poll();setInterval(poll,4000);
})();
