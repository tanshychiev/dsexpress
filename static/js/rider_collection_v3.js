(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  const gallery=$('ds-photo-gallery');
  if(!gallery)return;
  const tr=x=>(window.dsTranslate||window.dsUI||(v=>v))(x);
  const image=$('ds-gallery-image'),stage=$('ds-gallery-stage'),thumbs=$('ds-gallery-thumbs');
  const prev=$('ds-gallery-prev'),next=$('ds-gallery-next'),details=$('ds-gallery-details'),all=$('ds-gallery-all');
  let rows=[],index=0,origin=null,start=null;
  function render(){
    const row=rows[index];if(!row)return;
    const d=row.dataset;
    $('ds-gallery-error').hidden=true;image.hidden=false;image.src=d.photo;
    $('ds-gallery-index').textContent=(index+1)+' / '+rows.length;
    $('ds-gallery-shop').textContent=d.shop;
    $('ds-gallery-status').textContent=row.querySelector('.ds-route-state').textContent.trim();
    $('ds-gallery-track').textContent=d.track;$('ds-gallery-address').textContent=d.address;$('ds-gallery-cod').textContent='COD $'+d.cod;
    const done=$('ds-gallery-done');done.hidden=!d.doneUrl;if(d.doneUrl)done.href=d.doneUrl;else done.removeAttribute('href');
    prev.disabled=index===0;next.disabled=index===rows.length-1;
    thumbs.querySelectorAll('button').forEach((b,i)=>b.setAttribute('aria-current',String(i===index)));
  }
  function shift(n){if(index+n>=0&&index+n<rows.length){index+=n;render();}}
  function toggle(button,panel,show){button.setAttribute('aria-expanded',String(show));panel.hidden=!show;}
  function open(section,row,button){
    rows=[...section.querySelectorAll('.ds-route-item')];if(!rows.length)return;
    origin=button;index=Math.max(0,rows.indexOf(row));thumbs.replaceChildren();
    toggle(all,thumbs,false);toggle(details,$('ds-gallery-info'),false);
    details.textContent=tr('Show details');render();gallery.showModal();
  }
  $('ds-gallery-close').addEventListener('click',()=>gallery.close());
  gallery.addEventListener('close',()=>{image.removeAttribute('src');thumbs.replaceChildren();rows=[];origin?.focus();});
  image.addEventListener('error',()=>{if(gallery.open){image.hidden=true;$('ds-gallery-error').hidden=false;}});
  prev.addEventListener('click',()=>shift(-1));next.addEventListener('click',()=>shift(1));
  gallery.addEventListener('keydown',e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();shift(e.key==='ArrowLeft'?-1:1);}});
  stage.addEventListener('touchstart',e=>{if(e.touches.length===1&&!e.target.closest('button'))start={x:e.touches[0].clientX,y:e.touches[0].clientY};else start=null;},{passive:true});
  stage.addEventListener('touchend',e=>{if(!start)return;const t=e.changedTouches[0],dx=t.clientX-start.x,dy=t.clientY-start.y;start=null;if(Math.abs(dx)>45&&Math.abs(dx)>Math.abs(dy)*1.4)shift(dx<0?1:-1);},{passive:true});
  stage.addEventListener('touchcancel',()=>{start=null;});
  details.addEventListener('click',()=>{const show=details.getAttribute('aria-expanded')!=='true';toggle(details,$('ds-gallery-info'),show);details.textContent=tr(show?'Hide details':'Show details');});
  all.addEventListener('click',()=>{
    const show=all.getAttribute('aria-expanded')!=='true';toggle(all,thumbs,show);
    if(show&&!thumbs.children.length)rows.forEach((row,i)=>{
      const b=document.createElement('button'),img=document.createElement('img'),n=document.createElement('span');
      b.type='button';b.setAttribute('aria-label',tr('Parcel photo')+' '+(i+1));b.setAttribute('aria-current',String(i===index));
      img.src=row.dataset.photo;img.loading='lazy';img.alt='';n.textContent=i+1;b.append(img,n);
      b.addEventListener('click',()=>{index=i;render();toggle(all,thumbs,false);});thumbs.append(b);
    });
  });
  document.querySelectorAll('[data-batch-id]').forEach(section=>{
    const list=section.querySelector('.ds-route-list'),form=section.querySelector('.ds-route-form'),edit=section.querySelector('.ds-reorder-toggle');
    if(!list||!form||!edit)return;
    const message=form.querySelector('.ds-route-message'),result=section.querySelector('.ds-route-result');
    const ordered=()=>[...list.querySelectorAll('.ds-route-item')];
    let original=[],editing=false,busy=false;
    const refresh=()=>ordered().forEach((row,i)=>{row.querySelector('.ds-index').textContent=i+1;row.querySelector('.ds-route-move').hidden=!editing;row.querySelector('[data-move="-1"]').disabled=busy||i===0;row.querySelector('[data-move="1"]').disabled=busy||i===ordered().length-1;});
    const setEditing=flag=>{editing=flag;form.hidden=!flag;edit.disabled=flag;list.classList.toggle('is-reordering',flag);refresh();};
    edit.addEventListener('click',()=>{original=ordered();message.textContent='';result.hidden=true;setEditing(true);});
    form.querySelector('.ds-route-cancel').addEventListener('click',()=>{if(busy)return;original.forEach(row=>list.append(row));setEditing(false);});
    list.addEventListener('click',e=>{
      const b=e.target.closest('[data-move]');if(!b||!editing||busy)return;
      const row=b.closest('.ds-route-item'),other=Number(b.dataset.move)<0?row.previousElementSibling:row.nextElementSibling;
      if(other){if(Number(b.dataset.move)<0)list.insertBefore(row,other);else list.insertBefore(other,row);refresh();b.focus();}
    });
    section.querySelector('[data-gallery-all]')?.addEventListener('click',e=>open(section,null,e.currentTarget));
    list.querySelectorAll('.ds-photo-thumb').forEach(b=>b.addEventListener('click',()=>open(section,b.closest('.ds-route-item'),b)));
    form.addEventListener('submit',async e=>{
      e.preventDefault();if(busy||!editing)return;busy=true;refresh();
      const submit=form.querySelector('button[type=submit]');submit.disabled=true;form.querySelector('.ds-route-cancel').disabled=true;
      message.dataset.error='false';message.textContent=tr('Saving…');
      try{
        const response=await fetch(form.dataset.url,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':form.elements.csrfmiddlewaretoken.value},body:JSON.stringify({batch_id:Number(section.dataset.batchId),item_ids:ordered().map(r=>Number(r.dataset.itemId))})});
        const data=await response.json();if(!response.ok||!data.ok)throw Error(data.error||tr('Unable to save.'));
        setEditing(false);result.hidden=false;result.textContent=data.message;
      }catch(err){message.dataset.error='true';message.textContent=err.message||tr('Unable to save.');}
      finally{busy=false;submit.disabled=false;form.querySelector('.ds-route-cancel').disabled=false;refresh();}
    });
    refresh();
  });
})();
