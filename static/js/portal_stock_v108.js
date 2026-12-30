(function(){
  "use strict";
  const list=document.getElementById("portal-stock-list");
  if(!list)return;
  const families=Array.from(list.querySelectorAll("[data-stock-family]"));
  const standalone=Array.from(list.querySelectorAll(":scope > [data-stock-item]"));
  const input=document.getElementById("stockSearch");
  const clear=document.getElementById("portal-stock-clear");
  const expand=document.getElementById("portal-stock-expand");
  const count=document.getElementById("portal-stock-result-count");
  const noMatch=document.getElementById("portal-stock-no-match");
  const norm=value=>String(value||"").normalize("NFKC").toLowerCase().trim();
  function syncExpand(){
    if(!expand)return;
    const visible=families.filter(f=>!f.hidden);
    expand.hidden=!visible.length;
    expand.textContent=visible.length&&visible.every(f=>f.open)?expand.dataset.collapseLabel:expand.dataset.expandLabel;
  }
  const saved=new Map(families.map(f=>[f,f.open]));
  function filter(){
    const words=norm(input?.value).split(/\s+/).filter(Boolean);
    const match=row=>words.every(word=>norm(row.dataset.search).includes(word));
    let n=0;
    families.forEach(f=>{
      const rows=Array.from(f.querySelectorAll("[data-stock-item]"));
      const visible=rows.some(match);
      f.hidden=!visible;
      if(visible)n+=rows.length;
      if(words.length&&visible)f.open=true;
      else if(!words.length)f.open=saved.get(f);
    });
    standalone.forEach(row=>{row.hidden=!match(row);if(!row.hidden)n++;});
    if(clear)clear.hidden=!words.length;
    if(noMatch)noMatch.hidden=!!n||!words.length;
    if(count)count.textContent=words.length?String(n)+" / "+String(standalone.length+families.reduce((sum,f)=>sum+f.querySelectorAll("[data-stock-item]").length,0)):count.dataset.default||"";
    syncExpand();
  }
  if(input)input.addEventListener("input",filter);
  if(clear)clear.addEventListener("click",()=>{input.value="";filter();input.focus();});
  if(expand)expand.addEventListener("click",()=>{
    const visible=families.filter(f=>!f.hidden);
    const open=!visible.every(f=>f.open);
    visible.forEach(f=>{f.open=open;if(!norm(input?.value))saved.set(f,open);});
    syncExpand();
  });
  families.forEach(f=>f.addEventListener("toggle",()=>{if(!norm(input?.value))saved.set(f,f.open);syncExpand();}));
  syncExpand();
  const table=document.getElementById("portal-stock-table");
  if(table){
    const print=document.getElementById("portal-stock-print");
    if(print)print.onclick=()=>window.print();
    const grid=document.getElementById("inventoryTable");
    if(grid&&grid.tBodies.length){
      let last=-1,ascending=true;
      Array.from(grid.tHead.rows[0].cells).forEach((th,index)=>{
        const sort=()=>{
          ascending=last===index?!ascending:true;last=index;
          Array.from(grid.tHead.rows[0].cells).forEach(cell=>cell.removeAttribute("aria-sort"));
          th.setAttribute("aria-sort",ascending?"ascending":"descending");
          const rows=Array.from(grid.tBodies[0].rows).filter(row=>row.cells.length>index);
          rows.sort((a,b)=>{const x=a.cells[index].dataset.value||a.cells[index].textContent.trim(),y=b.cells[index].dataset.value||b.cells[index].textContent.trim();const order=th.dataset.type==="number"?Number(x)-Number(y):x.localeCompare(y,undefined,{numeric:true});return ascending?order:-order;});
          rows.forEach(row=>grid.tBodies[0].appendChild(row));
        };
        if(index!==1){th.tabIndex=0;th.style.cursor="pointer";th.addEventListener("click",sort);th.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();sort();}});}
      });
    }
    let wasOpen;
    window.addEventListener("beforeprint",()=>{wasOpen=table.open;table.open=true;});
    window.addEventListener("afterprint",()=>{if(wasOpen!==undefined)table.open=wasOpen;});
  }
})();
