(() => {
  const root=document.getElementById('ds-personal-nav');
  if(!root)return;
  const nav=root.closest('nav'), group=root.querySelector('.ds-pin-list'), error=root.querySelector('.ds-pin-error');
  const csrf=document.querySelector('.logout-form [name=csrfmiddlewaretoken]')?.value;
  const originals=new Map();let pins=new Set(),busy=false;
  const icon='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 3l6 6-4 2-3 5-2-2-6 6-2-2 6-6-2-2 5-3 2-4z"/></svg>';
  function control(path, label){
    const b=document.createElement('button');b.type='button';b.className='ds-pin-control';b.innerHTML=icon;
    const update=()=>{const on=pins.has(path);b.setAttribute('aria-pressed',String(on));b.title=(on?root.dataset.unpin:root.dataset.pin)+' '+label;b.setAttribute('aria-label',b.title);};
    b.dataset.pinPath=path;update();
    b.addEventListener('click',async()=>{
      if(busy||!csrf)return;
      busy=true;error.hidden=true;
      try{
        const res=await fetch(root.dataset.url,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':csrf,'Accept':'application/json'},body:JSON.stringify({path,pinned:!pins.has(path)})});
        if(!res.ok)throw Error();const data=await res.json();pins=new Set(data.pins);render();
      }catch(_){error.hidden=false;}finally{busy=false;}
    });
    b.refresh=update;return b;
  }
  function row(link,path,label){const wrapper=document.createElement('div');wrapper.className='ds-pin-row';wrapper.append(link,control(path,label));return wrapper;}
  function render(){
    group.replaceChildren();
    for(const path of pins){
      const saved=originals.get(path);if(!saved)continue;
      const copy=saved.link.cloneNode(true);
      copy.removeAttribute('id');copy.querySelectorAll('[id]').forEach(el=>el.removeAttribute('id'));
      copy.addEventListener('click',()=>{document.getElementById('sidebar')?.classList.remove('mobile-open');document.getElementById('mobileBackdrop')?.classList.remove('show');});
      group.append(row(copy,path,saved.label));
    }
    root.querySelector('.ds-pin-heading').hidden=!group.children.length;
    // Error message remains visible even if there are no pinned links.
    root.classList.toggle('has-pins',!!group.children.length);
    nav.querySelectorAll('.ds-pin-control').forEach(b=>b.refresh?.());
  }
  async function init(){
    try{const res=await fetch(root.dataset.url,{credentials:'same-origin',cache:'no-store'});if(!res.ok)return;const data=await res.json();pins=new Set(data.pins);}
    catch(_){return;}
    nav.querySelectorAll('.menu-group > a.menu-item[href]').forEach(link=>{
      const url=new URL(link.href,location.href);
      if(url.origin!==location.origin || url.hash)return;
      const path=url.pathname+url.search;
      const label=link.querySelector('.menu-label')?.textContent.trim()||link.textContent.trim();
      if(!originals.has(path))originals.set(path,{link,label});
      const parent=link.parentNode;const wrapper=document.createElement('div');wrapper.className='ds-pin-row';parent.insertBefore(wrapper,link);wrapper.append(link,control(path,label));
    });
    render();
  }
  init();
})();
