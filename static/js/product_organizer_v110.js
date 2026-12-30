(function(){
 "use strict";
 const norm=s=>String(s||"").normalize("NFKC").toLowerCase().trim();
 const matches=(query,text)=>norm(query).split(/\s+/).filter(Boolean).every(word=>norm(text).includes(word));
 const overview=document.getElementById("org-board");
 if(overview){
  const search=document.getElementById("org-overview-search"),tabs=Array.from(document.querySelectorAll("[data-org-filter]"));
  let filter="all";
  const sync=()=>{
   tabs.forEach(t=>{const on=t.dataset.orgFilter===filter;t.classList.toggle("active",on);t.setAttribute("aria-pressed",String(on));});
   const q=search.value.trim();
   overview.classList.toggle("org-one-column",filter!=="all");
   overview.querySelectorAll("[data-org-section]").forEach(section=>{
    section.hidden=filter!=="all"&&section.dataset.orgSection!==filter;
    const entries=Array.from(section.querySelectorAll("[data-org-entry]"));
    entries.forEach(entry=>{entry.hidden=!matches(q,entry.dataset.search);if(q&&!entry.hidden)entry.querySelectorAll("details").forEach(d=>d.open=true);});
    section.querySelector("[data-org-empty]").hidden=!entries.length||entries.some(entry=>!entry.hidden);
   });
  };
  tabs.forEach(tab=>tab.addEventListener("click",()=>{filter=tab.dataset.orgFilter;sync();}));
  search.addEventListener("input",sync);sync();
 }
 const edit=document.getElementById("org-edit-cover");
 if(edit)edit.addEventListener("click",()=>{const panel=document.getElementById("org-parent-edit");panel.open=!panel.open;if(panel.open)panel.querySelector("input[name=rename_to]").focus();});
 document.querySelectorAll("form[data-org-confirm]").forEach(form=>form.addEventListener("submit",e=>{if(!window.confirm(form.dataset.orgConfirm))e.preventDefault();}));
 const form=document.getElementById("org-assign-form");if(!form)return;
 const rows=Array.from(form.querySelectorAll("[data-org-pick-row]")),search=document.getElementById("org-pick-search"),tabs=Array.from(form.querySelectorAll("[data-org-pick]")),target=document.getElementById("org-target"),newName=document.getElementById("org-new-name"),save=document.getElementById("org-save");
 const check=row=>row.querySelector("input[type=checkbox]");
 let filter=form.dataset.mode==="assign"||!rows.some(row=>row.dataset.kind==="unassigned")?"all":"unassigned";
 function sync(){
  tabs.forEach(tab=>{const on=tab.dataset.orgPick===filter;tab.classList.toggle("active",on);tab.setAttribute("aria-pressed",String(on));});
  let selected=0,visible=0;
  rows.forEach(row=>{
   row.hidden=(filter!=="all"&&row.dataset.kind!==filter)||!matches(search.value,row.dataset.search);
   if(!row.hidden)visible++;
   const on=check(row).checked;
   row.querySelector(".org-variant-input").disabled=!on;row.classList.toggle("org-selected-row",on);
   if(on)selected++;
  });
  if(target&&newName){newName.disabled=target.value!=="new";newName.required=!newName.disabled;document.getElementById("org-new-wrap").hidden=newName.disabled;}
  document.getElementById("org-count").textContent=selected+" selected";
  document.getElementById("org-pick-empty").hidden=!!visible||!rows.length;
  save.disabled=!selected;
 }
 tabs.forEach(tab=>tab.addEventListener("click",()=>{filter=tab.dataset.orgPick;sync();}));
 search.addEventListener("input",sync);form.addEventListener("change",sync);
 document.getElementById("org-select-visible").onclick=()=>{rows.forEach(row=>{if(!row.hidden)check(row).checked=true;});sync();};
 document.getElementById("org-clear").onclick=()=>{rows.forEach(row=>check(row).checked=false);sync();};
 form.addEventListener("submit",e=>{sync();if(save.disabled)e.preventDefault();});sync();
})();
