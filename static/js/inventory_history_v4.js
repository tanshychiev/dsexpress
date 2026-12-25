(() => {
  'use strict';
  const form=document.getElementById('ih-filter');
  if(!form)return;
  const seller=document.getElementById('ih-seller'),input=document.getElementById('ih-product'),id=document.getElementById('ih-product-id'),box=document.getElementById('ih-product-results');
  const period=document.getElementById('ih-period'),from=document.getElementById('ih-from'),to=document.getElementById('ih-to');
  let timer,controller,seq=0;
  function hide(){box.hidden=true;input.setAttribute('aria-expanded','false');box.replaceChildren();}
  function show(){box.hidden=false;input.setAttribute('aria-expanded','true');}
  function message(text){const p=document.createElement('p');p.textContent=text;box.replaceChildren(p);show();}
  function cancel(){clearTimeout(timer);controller?.abort();seq++;}
  async function search(){
    cancel();
    const query=input.value.trim(),selectedSeller=seller.value;
    if(id.value||(!query&&!selectedSeller)){hide();return;}
    const key=seq;
    controller=new AbortController();
    const url=new URL(input.dataset.url,window.location.origin);
    url.searchParams.set('q',query);url.searchParams.set('seller_id',selectedSeller);
    try{
      const r=await fetch(url,{credentials:'same-origin',headers:{Accept:'application/json'},signal:controller.signal});
      if(!r.ok)throw Error();
      const data=await r.json();if(key!==seq)return;
      box.replaceChildren();
      if(!data.results.length){message(box.dataset.empty);return;}
      data.results.forEach(item=>{
        const b=document.createElement('button'),title=document.createElement('b'),detail=document.createElement('small');
        b.type='button';b.className='ih-suggestion';title.textContent=item.name;
        detail.textContent=[item.seller,item.sku,item.active?'':box.dataset.inactive].filter(Boolean).join(' · ');
        b.append(title,detail);
        b.addEventListener('click',()=>{
          id.value=String(item.id);input.value=[item.name,item.sku].filter(Boolean).join(' · ');
          // Selection is explicit: show the chosen product, not all search matches.
          cancel();hide();form.requestSubmit();
        });
        box.append(b);
      });
      show();
    }catch(e){if(e.name!=='AbortError'&&key===seq)message(box.dataset.error);}
  }
  input.addEventListener('input',()=>{id.value='';cancel();hide();timer=setTimeout(search,220);});
  input.addEventListener('focus',()=>{if(!id.value)search();});
  input.addEventListener('keydown',e=>{
    if(e.key==='Escape'){cancel();hide();}
    if(e.key==='ArrowDown'&&!box.hidden){e.preventDefault();box.querySelector('button')?.focus();}
  });
  box.addEventListener('keydown',e=>{
    if(e.key==='Escape'){cancel();hide();input.focus();}
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){
      const options=[...box.querySelectorAll('button')],i=options.indexOf(document.activeElement);
      if(i<0)return;e.preventDefault();const next=i+(e.key==='ArrowDown'?1:-1);
      if(next<0)input.focus();else options[Math.min(next,options.length-1)].focus();
    }
  });
  seller.addEventListener('change',()=>{id.value='';input.value='';cancel();hide();input.focus();});
  document.addEventListener('click',e=>{if(e.target!==input&&e.target!==seller&&!box.contains(e.target)){cancel();hide();}});
  [from,to].forEach(el=>el.addEventListener('change',()=>{period.value='custom';}));
  form.addEventListener('submit',()=>{cancel();hide();});
})();
