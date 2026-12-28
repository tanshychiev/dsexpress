/* V10.7: fixed two-row mobile assignment cards. Original cells and controls stay in place. */
(() => {
  'use strict';
  const selector = 'table[data-ds-compact]';
  const t = s => typeof window.dsTranslate === 'function' ? window.dsTranslate(s) :
    typeof window.dsUI === 'function' ? window.dsUI(s) : s;
  const expanded = new Map();
  const label = el => (el.textContent || '').replace(/\s+/g, ' ').trim();
  const footerClass = 'ds-compact-footer';
  const originalCells = row => Array.from(row.cells).filter(c => !c.classList.contains(footerClass));
  const control = 'button,a,input,textarea,select,summary';
  function setExpanded(row,button,key,on) {
    row.classList.toggle('ds-compact-expanded',on);
    button.setAttribute('aria-expanded',String(on));
    button.textContent=t(on?'See less':'See more');
    expanded.set(key,on);
  }
  function exception(row,cells) {
    row.classList.add('ds-compact-exception');
    cells.forEach(c => {
      if (!label(c) && !c.querySelector(control)) c.classList.add('ds-compact-empty-cell');
    });
  }
  function enhance(table) {
    const head = table.tHead?.rows;
    if (!head || head.length !== 1) return;
    const headers = Array.from(head[0].cells);
    if (!headers.length || headers.some(c => c.colSpan !== 1 || c.rowSpan !== 1 || !c.dataset.dsRole)) return;
    const rows = Array.from(table.tBodies).flatMap(b => Array.from(b.rows));
    // True spanning rows cannot be safely reflowed. Individual malformed/empty rows
    // must not cause the entire valid list to fall back to the old tall layout.
    if (rows.some(r => originalCells(r).some(c => c.rowSpan !== 1))) return;
    const roles = headers.map(h => h.querySelector('input[type=checkbox]') ? 'check' : h.dataset.dsRole);
    const isBatch = table.dataset.dsCompact === 'batch';
    const scan = !isBatch && (table.hasAttribute('data-ds-show-track') ||
      table.hasAttribute('data-live-table') || table.hasAttribute('data-review-key') ||
      roles.includes('check') || /clearpp_detail/.test(table.dataset.dsCompactKey || ''));
    const key = table.dataset.dsCompactKey || 'assignment';
    table.classList.toggle('ds-compact-scan',scan);
    headers.forEach(h => {
      const box = h.querySelector('input[type=checkbox]');
      if (box) {
        h.classList.add('ds-compact-header-check');
        h.dataset.dsCompactLabel = box.getAttribute('aria-label') || box.title || t('Select all');
      }
    });
    if (table.hasAttribute('data-ds-sortable') && !table.dataset.dsSortBuilt) {
      const links=Array.from(table.tHead.querySelectorAll('a[href]'));
      if (links.length) {
        const details=document.createElement('details');details.className='ds-compact-sort';
        const summary=document.createElement('summary');summary.textContent=t('Sort');details.append(summary);
        const group=document.createElement('div');
        for (const a of links) {const link=document.createElement('a');link.href=a.href;link.textContent=label(a);group.append(link);}
        details.append(group);table.before(details);
      }
      table.dataset.dsSortBuilt='1';
    }
    rows.forEach((row,index) => {
      const cells = originalCells(row);
      if (row.classList.contains('ds-compact-row') || row.classList.contains('ds-compact-exception')) return;
      if (cells.length === 1 && cells[0].colSpan > 1) {
        row.classList.add('ds-compact-empty');return;
      }
      if (cells.length !== headers.length || cells.some(c => c.colSpan !== 1)) {
        exception(row,cells);return;
      }
      const identity = cells.filter((c,i) => ['track','batchid'].includes(roles[i]))
        .map(label).join('|') || String(index);
      const rowKey=key+'|'+identity;
      // A primary batch status and parcel status get a reserved place in row 1/2.
      // For Clear PP the final status is the actual clear state. Other status fields
      // are retained under More alongside price, reason, tracking and full details.
      const statusIndex = isBatch && /clearpp_list/.test(key) ? roles.lastIndexOf('status') : roles.indexOf('status');
      let primary = null;
      cells.forEach((cell,i) => {
        let role = roles[i];
        if (isBatch && role === 'batchid') role=roles.includes('hero')?'extra':'hero';
        if (role === 'status' && i !== statusIndex) role='extra';
        if (role === 'track' && !scan && !row.classList.contains('row-error')) role='extra';
        if (role === 'action' && cell.querySelector('input[type=checkbox]') && !cell.querySelector('button,a,select,textarea')) role='check';
        cell.dataset.dsCompactRole = role;
        cell.dataset.dsCompactLabel = role === 'check' && !label(headers[i]) ? t('Select') :
          label(headers[i]).replace(/\s*[▲▼↕]$/,'');
        // Keep price in the expanded card; COD remains immediately visible.
        let detail = role === 'extra' || (!isBatch && role === 'price') || (isBatch && role === 'time');
        if (isBatch && role === 'action') {
          const links=Array.from(cell.querySelectorAll('a[href]'));
          const link=links.find(a => a.hasAttribute('data-ds-orders') || label(a) === t('Open') || label(a) === 'Open');
          if (link && !primary) {
            primary=link;
            // Only duplicate plain navigation, never a form/button/mutation.
            link.classList.add('ds-compact-original-open');
            const controls=Array.from(cell.querySelectorAll(control));
            if (controls.length === 1 && controls[0] === link) cell.classList.add('ds-compact-primary-only');
          }
          detail=true;
        }
        if (!isBatch && role === 'action' && !scan) detail=true;
        if (detail) cell.classList.add('ds-compact-detail');
        if (role === 'action' && !cell.querySelector(control)) cell.classList.add('ds-compact-empty-action');
        if (['hero','location'].includes(role) && label(cell) && !cell.hasAttribute('title')) cell.setAttribute('title',label(cell));
        cell.querySelectorAll('[data-ds-icon]').forEach(el => {
          const name=label(el);
          if (name && !el.hasAttribute('aria-label')) el.setAttribute('aria-label',name);
          if (name && !el.hasAttribute('title')) el.title=name;
        });
        if (isBatch && role === 'time') {
          const date=cells[roles.indexOf('date')];
          if (date) {
            const time=document.createElement('span');time.className='ds-compact-date-time';
            time.textContent=label(cell);date.append(time);
          }
        }
      });
      const footer=document.createElement('td');footer.className=footerClass;
      const button=document.createElement('button');button.type='button';button.className='ds-compact-more';
      const hasDetail = cells.some(c=>c.classList.contains('ds-compact-detail') && !c.classList.contains('ds-compact-primary-only')) ||
        cells.some(c=>['hero','location'].includes(c.dataset.dsCompactRole));
      if (hasDetail) {
        footer.append(button);
        setExpanded(row,button,rowKey,expanded.get(rowKey) ?? row.classList.contains('row-error'));
        button.addEventListener('click',()=>setExpanded(row,button,rowKey,button.getAttribute('aria-expanded')!=='true'));
      }
      if (primary) {
        const link=document.createElement('a');link.className='ds-compact-orders';
        link.href=primary.href;link.textContent=t('Orders')+' →';
        for (const attr of ['target','rel','title']) {
          const val=primary.getAttribute(attr);if(val)link.setAttribute(attr,val);
        }
        footer.append(link);
      }
      if (hasDetail || primary) row.append(footer);
      row.classList.add('ds-compact-row');
      row.classList.toggle('ds-compact-has-check',roles.includes('check'));
      row.classList.toggle('ds-compact-has-status',roles.includes('status'));
      row.classList.toggle('ds-compact-has-location',roles.includes('location'));
    });
    table.classList.add('ds-compact-ready');
    if (table.hasAttribute('data-review-key')) {
      document.querySelector('[data-review-controls="'+table.dataset.reviewKey+'"]')?.classList.add('ds-compact-review-controls');
    }
    document.documentElement.classList.add('ds-compact-page');
  }
  // A malformed table cannot stop compacting the remaining assignment lists.
  const safeEnhance = table => {try {enhance(table);} catch(err) {console.warn('Assignment card enhancement:',err);}};
  function start() {
    document.querySelectorAll(selector).forEach(safeEnhance);
    if (typeof MutationObserver === 'function') {
      const pending=new Set();let scheduled=false;
      new MutationObserver(records => {
        for (const record of records) {
          const table=record.target.closest?.(selector);if(table)pending.add(table);
          for (const node of record.addedNodes) {
            if (node.nodeType!==1) continue;
            if (node.matches(selector))pending.add(node);
            node.querySelectorAll(selector).forEach(t=>pending.add(t));
          }
        }
        if (pending.size && !scheduled) {
          scheduled=true;
          queueMicrotask(()=>{scheduled=false;const tables=Array.from(pending);pending.clear();tables.filter(t=>t.isConnected).forEach(safeEnhance);});
        }
      }).observe(document.body,{childList:true,subtree:true});
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',start);
  else start();
})();
