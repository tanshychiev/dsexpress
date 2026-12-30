/* Progressive enhancement: preserve existing field names, form submission, options and event handlers. */
(function(){
  "use strict";
  if(window.DSPicker || !window.HTMLDialogElement || !HTMLDialogElement.prototype.showModal) return;
  const tr = s => typeof window.dsTranslate === "function" ? window.dsTranslate(s) : s;
  const elem=(tag,cls,text)=>{const el=document.createElement(tag);if(cls)el.className=cls;if(text!=null)el.textContent=text;return el;};
  const button=(cls,text)=>{const el=elem("button",cls,tr(text));el.type="button";return el;};
  const norm=s=>String(s??"").normalize("NFKC").toLowerCase().replace(/[០-៩]/g,c=>String(c.charCodeAt(0)-0x17e0)).trim();
  const matching=(q,t)=>norm(q).split(/\s+/).every(x=>norm(t).includes(x));
  let current=null;
  function pick(config){
    if(current)current.close();
    const dialog=elem("dialog","ds-picker");dialog.setAttribute("aria-label",tr(config.title||"Choose option"));
    const shell=elem("div","ds-picker-shell"), head=elem("header","ds-picker-head"), title=elem("h2","ds-picker-title",tr(config.title||"Choose option")), close=button("ds-picker-close","Close");
    head.append(title,close);const searchWrap=elem("div","ds-picker-searchbox"),search=elem("input","ds-picker-search");
    search.type="search";search.placeholder=tr("Search by name, code or number");search.setAttribute("aria-label",search.placeholder);search.autocomplete="off";searchWrap.append(search);
    const results=elem("div","ds-picker-results");results.setAttribute("role","listbox");if(config.multiple)results.setAttribute("aria-multiselectable","true");
    const status=elem("div","ds-picker-status");status.setAttribute("role","status");
    const footer=elem("div","ds-picker-footer"), left=elem("div");left.append(status);footer.append(left);
    const more=button("ds-picker-more","More results");more.hidden=true;footer.append(more);
    const selected=new Set(config.selected||[]);let controller,timer,page=1,query="",items=[],generation=0,retry=null;
    if(config.clear){const clear=button("ds-picker-clear","Clear / All");footer.append(clear);clear.onclick=()=>{config.clear();dialog.close();};}
    if(config.multiple){const apply=button("ds-picker-apply","Apply selection");footer.append(apply);apply.onclick=()=>{config.choose([...selected]);dialog.close();};}
    function render(){
      results.replaceChildren();
      if(!items.length){results.append(elem("p","ds-picker-status",tr("No matching results")));return;}
      for(const item of items){
        const row=button("ds-picker-choice","");row.setAttribute("role","option");row.setAttribute("aria-selected",String(selected.has(item.id)));row.disabled=!!item.disabled;
        if(item.photo_url && /^(\/[^/]|https?:\/\/)/.test(item.photo_url)){const img=elem("img","ds-picker-photo");img.src=item.photo_url;img.alt="";img.loading="lazy";row.append(img);}
        const copy=elem("div","ds-picker-copy");copy.append(elem("strong",null,item.label));if(item.meta)copy.append(elem("small",null,item.meta));row.append(copy,elem("span","ds-picker-tag",selected.has(item.id)?tr("Selected"):tr("Choose")));
        row.onclick=()=>{if(config.multiple){selected.has(item.id)?selected.delete(item.id):selected.add(item.id);row.setAttribute("aria-selected",String(selected.has(item.id)));row.lastChild.textContent=selected.has(item.id)?tr("Selected"):tr("Choose");return;}config.choose(item);dialog.close();};
        results.append(row);
      }
    }
    async function load(next=false){
      const token=++generation;
      controller?.abort();controller=new AbortController();
      if(!next){items=[];page=1;query=search.value;results.replaceChildren();}
      else page++;
      retry=null;more.textContent=tr("More results");status.textContent=tr("Searching…");more.hidden=true;more.disabled=true;
      try{
        const data=await config.load(query,page,controller.signal);
        if(token!==generation||!dialog.open)return;
        items=next?items.concat(data.items):data.items;render();
        status.textContent=items.length+(Number.isFinite(data.total)&&data.total>items.length?" / "+data.total:"")+" "+tr("results");more.hidden=!data.more;more.disabled=false;
      }catch(e){
        if(e.name!=="AbortError"&&token===generation){if(next)page--;retry=next;status.textContent=tr("Could not load results. Try again.");more.textContent=tr("Try again");more.hidden=false;more.disabled=false;}
      }
    }
    search.addEventListener("input",()=>{clearTimeout(timer);generation++;controller?.abort();results.replaceChildren();more.hidden=true;more.disabled=true;status.textContent=tr("Searching…");timer=setTimeout(()=>load(),150);});
    search.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();const first=results.querySelector("button:not(:disabled)");if(first)first.click();}else if(e.key==="ArrowDown"){e.preventDefault();results.querySelector("button:not(:disabled)")?.focus();}});
    more.onclick=()=>load(retry===null?true:retry);close.onclick=()=>dialog.close();dialog.addEventListener("click",e=>{if(e.target===dialog)dialog.close();});
    dialog.addEventListener("close",()=>{controller?.abort();clearTimeout(timer);dialog.remove();if(current===dialog)current=null;config.source?.focus({preventScroll:true});},{once:true});
    shell.append(head,searchWrap,results,footer);dialog.append(shell);document.body.append(dialog);current=dialog;dialog.showModal();search.focus({preventScroll:true});load();
  }
  function native(select){
    const options=[...select.options];const label=select.labels?.[0]?.textContent?.trim()||select.getAttribute("aria-label")||"Choose option";
    pick({source:select,title:label,multiple:select.multiple,selected:options.map((opt,i)=>opt.selected?i:-1).filter(x=>x>=0),
      load:async(q,page)=>{const matched=options.map((opt,i)=>({id:i,label:opt.textContent.trim()||"—",meta:opt.parentElement.tagName==="OPTGROUP"?opt.parentElement.label:"",disabled:opt.disabled||opt.parentElement.disabled})).filter(x=>matching(q,x.label+" "+x.meta));return {items:matched.slice((page-1)*100,page*100),more:matched.length>page*100};},
      choose:result=>{if(select.multiple){options.forEach((o,i)=>o.selected=result.includes(i));}else select.selectedIndex=result.id;select.dispatchEvent(new Event("input",{bubbles:true}));select.dispatchEvent(new Event("change",{bubbles:true}));}
    });
  }
  function eligible(el){return el instanceof HTMLSelectElement&&!el.disabled&&!el.dataset.nativeSelect&&el.size<=1&&!el.closest(".ds-picker,[contenteditable=true],.sheet-grid,.sheet-cell");}
  // Keep the native select itself visible/focusable (including validation and labels).
  document.addEventListener("pointerdown",e=>{if(eligible(e.target)&&e.button===0){e.preventDefault();e.stopPropagation();native(e.target);}},true);
  document.addEventListener("keydown",e=>{if(eligible(e.target)&&["Enter"," ","F4","ArrowDown"].includes(e.key)){e.preventDefault();e.stopPropagation();native(e.target);}},true);
  async function remoteLoad(kind,sellerId,q,page,signal,includeInactive=false){
    const url=kind==="seller"?"/api/sellers/autocomplete/":"/inventory/api/products/";
    const resp=await fetch(url+"?"+new URLSearchParams({q,page,seller_id:sellerId||"",include_inactive:includeInactive?"1":"0"}),{signal,headers:{Accept:"application/json"}});
    if(!resp.ok)throw Error(resp.status);
    const data=await resp.json();
    const rows=Array.isArray(data)?data:Array.isArray(data.results)?data.results:Array.isArray(data.items)?data.items:null;
    if(!rows)throw Error("Unexpected search response");
    const total=Number.isFinite(data.count)?data.count:undefined;
    const more=typeof data.has_more==="boolean"?data.has_more:(total!==undefined&&total>page*(kind==="seller"?40:80));
    return {items:rows.map(r=>({...r,id:String(r.id),label:kind==="seller"?(r.code?r.code+" · ":"")+r.name:(r.display_name||r.name),
      meta:kind==="seller"?[r.phone,r.is_active===false?tr("Inactive"):""].filter(Boolean).join(" · "):[r.sku,r.seller_name,("Available: "+r.available_qty)].filter(Boolean).join(" · ")})),more,total};
  }
  function bindRemote(input,hidden,kind,options={}){
    if(!input||!hidden||input.dataset.dsPicker)return;
    input.dataset.dsPicker="true";input.readOnly=true;input.classList.add("ds-picker-source");input.setAttribute("aria-haspopup","dialog");
    if(options.legacy)options.legacy.classList.add("ds-picker-legacy");
    const choose=()=>{if(input.disabled)return;if(options.requireSeller&&!options.seller?.()){alert(tr("Choose shop first."));return;}
      pick({source:input,title:options.title||(kind==="seller"?"Choose shop":"Choose product"),
        load:async(q,page,signal)=>{const data=await remoteLoad(kind,options.seller?.(),q,page,signal,options.includeInactive);
          if(options.allowCreate&&page===1&&q.trim())data.items.unshift({id:"new",name:q.trim(),label:"+ "+tr("Create product")+": "+q.trim(),meta:tr("New product"),createNew:true});
          return data;},selected:[hidden.value],
        choose:item=>{if(options.onChoose)options.onChoose(item);else{input.value=options.label?options.label(item):item.name+(item.code?" - "+item.code:item.sku?" - "+item.sku:"");hidden.value=item.id;hidden.dispatchEvent(new Event("change",{bubbles:true}));}},
        clear:options.allowClear?()=>{input.value="";hidden.value="";hidden.dispatchEvent(new Event("change",{bubbles:true}));options.onClear?.();}:null});};
    input.addEventListener("click",e=>{e.preventDefault();choose();});
    input.addEventListener("keydown",e=>{if(["Enter"," ","ArrowDown"].includes(e.key)){e.preventDefault();choose();}});
  }
  window.DSPicker={pick,bindRemote};
  function scan(){
    const $=id=>document.getElementById(id);
    for(const [i,h,b,clear] of [["seller_search","seller_id","seller_dropdown",true],["sellerSearch","sellerId","sellerDropdown",true],["inventory_seller_search","inventory_seller_id","inventory_seller_dropdown",true],["history_seller_search","history_seller_id","history_seller_dropdown",true],["sellerSearchInput","sellerHiddenInput","sellerDropdown",true]]){
      const input=$(i),hidden=$(h);if(!input||!hidden||hidden.tagName==="SELECT"||input.dataset.dsPicker)continue;
      bindRemote(input,hidden,"seller",{legacy:$(b),allowClear:clear,includeInactive:i==="seller_search"&&input.name==="seller"&&hidden.name==="seller_id",label:item=>i==="sellerSearchInput"?item.name:item.name+(item.code?" - "+item.code:""),
        onChoose:item=>{input.value=i==="sellerSearchInput"?item.name:item.name+(item.code?" - "+item.code:"");const changed=hidden.value!==item.id;hidden.value=item.id;
          if(changed){const pi=$("productSearch"),ph=$("productId");if(pi)pi.value="";if(ph)ph.value="";hidden.dispatchEvent(new Event("change",{bubbles:true}));}},
        onClear:()=>{const pi=$("productSearch"),ph=$("productId");if(pi)pi.value="";if(ph)ph.value="";}});
    }
    const historyChoose=$("ih-product-picker"), historyInput=$("ih-product"), historyId=$("ih-product-id"), historySeller=$("ih-seller");
    if(historyChoose&&historyInput&&historyId&&historySeller&&!historyChoose.dataset.bound){
      historyChoose.dataset.bound="1";historyChoose.hidden=false;
      historyChoose.onclick=()=>pick({source:historyChoose,title:"Choose product",selected:[historyId.value],
        load:async(q,page,signal)=>{
          const url=new URL(historyInput.dataset.url,location.origin);url.searchParams.set("q",q);url.searchParams.set("seller_id",historySeller.value);
          const r=await fetch(url,{signal,credentials:"same-origin",headers:{Accept:"application/json"}});if(!r.ok)throw Error(r.status);
          return {items:(await r.json()).results.map(item=>({...item,id:String(item.id),label:item.display_name||item.name,meta:[item.seller,item.sku,item.active?"":tr("Inactive")].filter(Boolean).join(" · ")})),more:false};
        },choose:item=>{historyId.value=item.id;historyInput.value=[item.name,item.sku].filter(Boolean).join(" · ");$("ih-filter").requestSubmit();},
        clear:()=>{historyInput.value="";historyId.value="";}});
    }
    bindRemote($("productSearch"),$("productId"),"product",{legacy:$("productDropdown"),seller:()=>$("sellerId")?.value||"",allowClear:true});
  }
  if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",scan);else scan();
})();
