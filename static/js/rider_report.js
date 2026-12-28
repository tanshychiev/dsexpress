(() => {
  const f=document.getElementById('report-find'),code=document.getElementById('code'),msg=document.getElementById('report-scan-status');if(!f||!code||!msg)return;
  const tr=v=>(window.dsTranslate||window.dsUI||(x=>x))(v);let busy=false;
  function status(text,state){msg.hidden=false;msg.textContent=text;msg.dataset.state=state;if((state==='error'||state==='success')&&!window.DSScanner?.awaiting())window.DSScanFeedback?.play(state);}
  f.addEventListener('submit',async e=>{
    e.preventDefault();if(busy||!code.value.trim())return;
    busy=true;const scan=document.getElementById('scan');if(scan)scan.disabled=true;status(tr('Checking parcel…'),'busy');
    try{const url=new URL(f.action,location.href);url.searchParams.set('code',code.value.trim());url.searchParams.set('ajax','1');
      const res=await fetch(url,{credentials:'same-origin',cache:'no-store'});const result=await res.json();
      if(!res.ok||!result.ok)throw Error(result.error||tr('Tracking number not found.'));
      status(tr('Parcel found'),'success');await window.DSScanner?.accept(true);
      const target=new URL(result.url,location.href);if(window.DSScanner?.continuing()){target.searchParams.set('scan_flow','1');try{sessionStorage.setItem('ds_camera_pending_report',code.value.trim());}catch(_){}}
      location.assign(target.href);
    }catch(e){status(e.message,'error');busy=false;if(scan)scan.disabled=false;if(!window.DSScanner?.reject(e.message))code.focus();}
  });
})();
