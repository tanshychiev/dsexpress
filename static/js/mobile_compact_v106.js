/* Mobile-only presentation. Keep all original cells, forms, controls and event handlers. */
(() => {
  'use strict';
  const selector='table[data-ds-compact]';
  const t=s=>(window.dsTranslate||window.dsUI||(v=>v))(s);
  const expanded=new Set();
  const label = el => el.textContent.replace(/\s+/g,' ').trim();
  const footerClass='ds-compact-footer';
  function setExpanded(row,button,key,on) {
    row.classList.toggle('ds-compact-expanded',on);
    button.setAttribute('aria-expanded',String(on));
    button.textContent=t(on?'See less':'See more');
    if(on)expanded.add(key);else expanded.delete(key);
  }
  function enhance(table) {
    const head=table.tHead?.rows;
    if(!head||head.length!==1)return;
    const headers=[...head[0].cells];
    if(!headers.length||headers.some(c=>c.colSpan!==1||c.rowSpan!==1||!c.dataset.dsRole))return;
    const rows=[...table.tBodies].flatMap(b=>[...b.rows]);
    const cellsOf=r=>[...r.cells].filter(c=>!c.classList.contains(footerClass));
    // Complex rows use their existing table layout rather than risk incorrect alignment.
    if(rows.some(r=>{const cs=cellsOf(r);return cs.some(c=>c.rowSpan!==1)||cs.reduce((n,c)=>n+c.colSpan,0)!==headers.length;}))return;
    const roles=headers.map(h=>h.querySelector('input[type=checkbox]')?'check':h.dataset.dsRole);
    const key=table.dataset.dsCompactKey;
    const isBatch=table.dataset.dsCompact==='batch';
    headers.forEach(h=>{
      const box=h.querySelector('input[type=checkbox]');
      if(box){h.classList.add('ds-compact-header-check');h.dataset.dsCompactLabel=box.getAttribute('aria-label')||box.title||t('Select all');}
    });
    if(table.hasAttribute('data-ds-sortable')&&!table.dataset.dsSortBuilt){
      const links=[...table.tHead.querySelectorAll('a[href]')];
      if(links.length){
        const details=document.createElement('details');details.className='ds-compact-sort';
        const summary=document.createElement('summary');summary.textContent=t('Sort');details.append(summary);
        const group=document.createElement('div');
        for(const a of links){const link=document.createElement('a');link.href=a.href;link.textContent=label(a);group.append(link);}
        details.append(group);table.before(details);
      }
      table.dataset.dsSortBuilt='1';
    }
    rows.forEach((row,index)=>{
      const cells=cellsOf(row);
      if(cells.length===1&&cells[0].colSpan>1){row.classList.add('ds-compact-empty');return;}
      if(row.classList.contains('ds-compact-row')||row.classList.contains('ds-compact-exception'))return;
      if(cells.some(c=>c.colSpan!==1)){
        // Unknown-code / partial-span rows remain fully visible, with their actual remove action.
        row.classList.add('ds-compact-exception');
        cells.forEach(c=>{if(!label(c)&&!c.querySelector('button,a,input,textarea,select'))c.classList.add('ds-compact-empty-cell');});
        return;
      }
      const identity=cells.filter((c,i)=>['track','batchid'].includes(roles[i])).map(label).join('|')||String(index);
      const rowKey=key+'|'+identity;
      cells.forEach((cell,i)=>{
        let role=roles[i];
        if(isBatch&&role==='batchid')role=roles.includes('hero')?'extra':'hero';
        if(role==='track'&&!table.hasAttribute('data-ds-show-track')&&!row.classList.contains('row-error'))role='extra';
        cell.dataset.dsCompactRole=role;
        cell.dataset.dsCompactLabel=label(headers[i]).replace(/\s*[▲▼↕]$/,'') || (role==='check'?t('Select'):'');
        if(role==='action'&&cell.querySelector('input[type=checkbox]')&&!cell.querySelector('button,a,select,textarea')){role=cell.dataset.dsCompactRole='check';cell.dataset.dsCompactLabel=t('Select');}
        if(role==='action'&&!cell.querySelector('a,button,input,select,textarea,summary'))cell.classList.add('ds-compact-empty-action');
        cell.querySelectorAll('[data-ds-icon]').forEach(el=>{
          const name=label(el);
          if(name&&!el.hasAttribute('aria-label'))el.setAttribute('aria-label',name);
          if(name&&!el.hasAttribute('title'))el.title=name;
        });
        if(isBatch&&role==='action'){
          const link=[...cell.querySelectorAll('a[href]')].find(a=>label(a)===t('Open'));
          if(link){link.classList.add('ds-compact-orders');link.dataset.dsCompactMobileLabel=t('Orders');}
        }
      });
      const hasExtra=cells.some(c=>c.dataset.dsCompactRole==='extra');
      if(hasExtra){
        const footer=document.createElement('td');footer.className=footerClass;
        const button=document.createElement('button');button.type='button';button.className='ds-compact-more';
        footer.append(button);row.append(footer);
        setExpanded(row,button,rowKey,expanded.has(rowKey));
        button.addEventListener('click',()=>setExpanded(row,button,rowKey,button.getAttribute('aria-expanded')!=='true'));
      }
      row.classList.add('ds-compact-row');
    });
    table.classList.add('ds-compact-ready');
    if(table.hasAttribute('data-review-key')){
      const controls=document.querySelector('[data-review-controls="'+table.dataset.reviewKey+'"]');
      controls?.classList.add('ds-compact-review-controls');
    }
    document.documentElement.classList.add('ds-compact-page');
  }
  function init(root=document){root.querySelectorAll(selector).forEach(enhance);}
  function start(){
    init();
    // Live scanning replaces table fragments; inbound previews also add rows.
    if(typeof MutationObserver==='function'){
      const pending=new Set();let scheduled=false;
      new MutationObserver(records=>{
        for(const record of records){
          const table=record.target.closest?.(selector);if(table)pending.add(table);
          for(const node of record.addedNodes){
            if(node.nodeType!==1)continue;
            if(node.matches(selector))pending.add(node);
            node.querySelectorAll(selector).forEach(t=>pending.add(t));
          }
        }
        if(pending.size&&!scheduled){
          scheduled=true;queueMicrotask(()=>{scheduled=false;const tables=[...pending];pending.clear();tables.filter(t=>t.isConnected).forEach(enhance);});
        }
      }).observe(document.body,{childList:true,subtree:true});
    }
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start);else start();
})();
