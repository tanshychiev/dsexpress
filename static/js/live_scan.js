(() => {
  'use strict';
  const t = window.dsUI || (v => v);
  const panel = document.getElementById('dsLivePanel');
  if (!panel) return;
  const status = document.getElementById('dsLiveStatus');
  const dialog = document.getElementById('dsScanDialog');
  const input = document.getElementById('dsBarcodeInput');
  const feedbacks = ['dsScanFeedback','dsInlineScanFeedback'].map(id => document.getElementById(id)).filter(Boolean);
  const pendings = ['dsScanPending','dsInlineScanPending'].map(id => document.getElementById(id)).filter(Boolean);
  const retries = ['dsScanRetry','dsInlineScanRetry'].map(id => document.getElementById(id)).filter(Boolean);
  const inline = document.getElementById('dsInlineBarcodeInput');
  const scanForm = document.querySelector('input[name="action"][value="scan_add"]')?.closest('form');
  const csrf = scanForm?.querySelector('[name="csrfmiddlewaretoken"]')?.value;
  const url = location.pathname;
  let revision = Number(panel.dataset.revision);
  let polling = false, refreshAgain = false, sending = false, failed = false;
  const queue = [];
  const phoneOpen = document.getElementById('dsLivePhoneOpen');
  let phoneSession = false;

  // Independent shipper verification uses real batch records. Disable the
  // scanner once any office device has verified that batch.
  function syncClosed(closed) {
    if (!panel.hasAttribute('data-closed')) return;
    panel.dataset.closed=closed?'1':'0';
    if (!closed) return;
    const opener=document.getElementById('dsLiveOpen');
    opener.disabled=true;opener.hidden=true;
    if(phoneOpen){phoneOpen.disabled=true;phoneOpen.hidden=true;}
    if(phoneSession && window.DSOfficeScan?.isOpen())window.DSOfficeScan.close();
    if(inline)inline.disabled=true;
    if(input)input.disabled=true;
    scanForm?.querySelectorAll('button[type=submit]').forEach(el=>el.disabled=true);
    document.querySelectorAll('[data-live-part="clear"] button').forEach(el=>el.disabled=true);
    if(dialog.open&&!queue.length)dialog.close();
  }
  function connection(message, online) {
    status.textContent = t(message);
    panel.classList.toggle('ds-live-offline', !online);
  }
  function labelRows(root = document) {
    root.querySelectorAll('[data-live-table]').forEach(table => {
      const labels = [...table.querySelectorAll('thead th')].map(th => th.textContent.trim());
      table.querySelectorAll('tbody tr').forEach(row => {
        let index = 0;
        for (const cell of row.cells) {
          const span = cell.colSpan || 1;
          if (span === 1) cell.dataset.label = labels[index] || '';
          else cell.classList.add('ds-live-span');
          index += span;
        }
      });
    });
  }
  const reviewModes = new Map();
  function applyReviewModes() {
    document.querySelectorAll('[data-review-key]').forEach(table => {
      const key = table.dataset.reviewKey;
      const mode = reviewModes.get(key) || {expanded:false, details:false};
      const controls = document.querySelector('[data-review-controls="' + key + '"]');
      if (!controls) return;
      table.classList.toggle('ds-review-compact', !mode.details);
      const rows = [...table.querySelectorAll('tbody tr[data-review-row]')];
      const normalRows = rows.filter(row => !row.classList.contains('row-error'));
      const hiddenCount = Math.max(0, normalRows.length - 5);
      const older = new Set(normalRows.slice(0, hiddenCount));
      for (const row of rows) {
        // The latest five normal rows are visible by default. Errors and
        // unknown-code rows are never hidden behind the expand button.
        row.hidden = older.has(row) && !mode.expanded;
      }
      const expand = controls.querySelector('[data-review-expand]');
      const details = controls.querySelector('[data-review-details]');
      controls.hidden = !rows.length;
      expand.hidden = hiddenCount === 0;
      expand.textContent = mode.expanded ? t('See less') : t('See more') + ' (' + hiddenCount + ')';
      expand.setAttribute('aria-expanded', String(mode.expanded));
      details.hidden = !rows.length;
      details.textContent = mode.details ? t('Hide details') : t('Show details');
      details.setAttribute('aria-expanded', String(mode.details));
    });
  }
  document.addEventListener('click', e => {
    const button = e.target.closest?.('[data-review-expand], [data-review-details]');
    if (!button) return;
    const key = button.dataset.reviewExpand || button.dataset.reviewDetails;
    const mode = reviewModes.get(key) || {expanded:false, details:false};
    if (button.dataset.reviewExpand) mode.expanded = !mode.expanded;
    else mode.details = !mode.details;
    reviewModes.set(key, mode);
    applyReviewModes();
  });
  labelRows();
  applyReviewModes();
  function refreshParts(doc) {
    const freshPanel = doc.getElementById('dsLivePanel');
    if (!freshPanel) throw Error('Session ended or page unavailable. Sign in again.');
    const newRevision = Number(freshPanel.dataset.revision);
    if (!Number.isFinite(newRevision) || newRevision < revision) return;
    // Keep shipper, remark, manual scan text and all prior checkbox decisions.
    const selections = new Map([...document.querySelectorAll('input[name="checked_ids"]')].map(el => [el.value, el.checked]));
    document.querySelectorAll('[data-live-part]').forEach(old => {
      const replacement = doc.querySelector('[data-live-part="' + old.dataset.livePart + '"]');
      if (!replacement) return;
      const scrolls = [...old.querySelectorAll('[class*="table-wrap"]')].map(el => el.scrollLeft);
      replacement.querySelectorAll('input[name="checked_ids"]').forEach(el => {
        if (selections.has(el.value)) el.checked = selections.get(el.value);
      });
      labelRows(replacement);
      old.replaceWith(replacement);
      [...replacement.querySelectorAll('[class*="table-wrap"]')].forEach((el,i) => el.scrollLeft = scrolls[i] || 0);
    });
    revision = newRevision;
    panel.dataset.revision = revision;
    if(freshPanel.hasAttribute('data-closed'))syncClosed(freshPanel.dataset.closed==='1');
    document.querySelectorAll('input[name="live_scan_revision"]').forEach(el => el.value = revision);
    applyReviewModes();
  }
  async function poll(urgent = false) {
    if (document.hidden) return;
    if (polling) {
      if (urgent === true) refreshAgain = true;
      return;
    }
    polling = true;
    try {
      const res = await fetch(url + '?live_scan_state=1', {cache:'no-store', credentials:'same-origin', headers:{Accept:'application/json'}});
      if (!res.ok || !res.headers.get('content-type')?.includes('application/json')) throw Error('Session ended or connection unavailable');
      const result = await res.json();
      if (result.revision !== revision) {
        // Don't update the revision while a destructive confirmation is visible.
        if (!document.querySelector('#confirmModal.show')) {
          const page = await fetch(url, {cache:'no-store', credentials:'same-origin'});
          if (!page.ok) throw Error('Could not refresh draft');
          const doc = new DOMParser().parseFromString(await page.text(), 'text/html');
          if (!document.querySelector('#confirmModal.show')) refreshParts(doc);
        }
      }
      if(panel.hasAttribute('data-closed')&&result.closed)syncClosed(true);
      connection(panel.dataset.closed==='1'?'Verification completed.':'Live · synced to account', true);
    } catch (e) {
      connection('Not synced · reconnecting', false);
    } finally {
      polling = false;
      if (refreshAgain) {
        refreshAgain = false;
        poll();
      }
    }
  }
  setInterval(poll, 1200);
  document.addEventListener('visibilitychange', poll);
  window.addEventListener('focus', poll);
  poll();

  function showFeedback(message, kind = '') {
    for (const feedback of feedbacks) {
      feedback.textContent = message;
      feedback.classList.toggle('ds-scan-error', kind === 'error');
      feedback.classList.toggle('ds-scan-duplicate', kind === 'duplicate');
    }
  }
  function updateQueue() {
    const text = queue.length ? queue.length + ' ' + t('pending:') + ' ' + queue.slice(0, 4).map(item=>item.code).join(', ') + (queue.length > 4 ? '…' : '') : '';
    pendings.forEach(node => node.textContent = text);
    retries.forEach(button => button.hidden = !failed);
  }
  async function pump() {
    if (sending || failed || !queue.length) return;
    if(panel.dataset.closed==='1'){failed=true;showFeedback(t('Already verified.'),'error');queue[0].resolve?.({accepted:false,message:t('Already verified.')});queue[0].resolve=null;updateQueue();return;}
    sending = true;
    try {
      while(queue.length) {
        const item = queue[0], code = item.code;
        const body = new URLSearchParams({csrfmiddlewaretoken:csrf, action:'scan_add', scan_codes:code});
        if (!csrf) throw Error('Sign in again before retrying.');
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 15000);
        let result;
        try {
          const res = await fetch(url, {
            method:'POST', body, credentials:'same-origin', cache:'no-store', signal:controller.signal,
            headers:{'X-DS-Live-Scan':'1','X-DS-Phone-Scan':item.phone?'1':'0','X-Requested-With':'XMLHttpRequest','Accept':'application/json'}
          });
          if (!res.headers.get('content-type')?.includes('application/json')) throw Error('Sign in again before retrying.');
          result = await res.json();
          if (!res.ok || !result.ok) throw Error(result.message || 'Scan could not be saved.');
        } finally { clearTimeout(timeout); }
        queue.shift();
        if (result.added === 0) {
          showFeedback('↻ ' + t('Already in scan list:') + ' ' + code, 'duplicate');
          item.resolve?.({accepted:false,message:t('Already in scan list:')});
        } else if(result.review_error) {
          showFeedback(result.review_error + ' · ' + code, 'error');
          item.resolve?.({accepted:false,message:result.review_error+' · '+t('Saved in review list. Remove or correct before confirming.')});
        } else {
          showFeedback('✓ ' + t('Added to scan list:') + ' ' + code);
          item.resolve?.({accepted:true,message:t('Added to scan list:')});
        }
        updateQueue();
        // Acknowledged by the shared account draft, not just by this browser.
        poll(true);
      }
    } catch(e) {
      failed = true;
      if(queue[0]?.resolve){queue[0].resolve({accepted:false,message:t('Not sent.')+' '+t(e.message)+' '+t('Pending codes are kept here.')});queue[0].resolve=null;}
      showFeedback(t('Not sent.') + ' ' + t(e.message) + ' ' + t('Pending codes are kept here.'), 'error');
      updateQueue();
    } finally { sending = false; }
  }

  function focusField(field) { field?.focus({preventScroll:true}); }
  function bindScanner(field, form) {
    if (!field || !form) return;
    let timer, lastTime = 0, burst = 0, previous = field.value, shiftNewline = false;
    const reset = () => { clearTimeout(timer); lastTime = 0; burst = 0; previous = field.value; };
    function enqueue() {
      reset();
      if(panel.dataset.closed==='1')return;
      const codes = field.value.split(/\r?\n/).map(code => code.trim()).filter(Boolean);
      if (!codes.length) return;
      if (codes.some(code => code.length > 160)) {
        showFeedback(t('Code is too long. Maximum 160 characters.'), 'error');
        return;
      }
      if (queue.length + codes.length > 200) {
        showFeedback(t('Pending queue full. Retry before scanning more.'), 'error');
        return;
      }
      queue.push(...codes.map(code=>({code})));
      field.value = '';
      reset();
      if (!failed && !sending) showFeedback(t('Sending:') + ' ' + codes[0]);
      updateQueue();
      focusField(field);
      pump();
    }
    form.addEventListener('submit', e => {
      e.preventDefault();
      enqueue();
    });
    field.addEventListener('keydown', e => {
      if (e.isComposing || e.keyCode === 229) return;
      // Keyboard-wedge scanners normally end every code with Enter or Tab.
      if (e.key === 'Enter' && e.shiftKey && field.tagName === 'TEXTAREA') {
        shiftNewline = true;
        clearTimeout(timer);
        return;
      }
      if (e.key === 'Enter' || (e.key === 'Tab' && !e.shiftKey && field.value.trim())) {
        e.preventDefault();
        enqueue();
      }
    });
    field.addEventListener('input', e => {
      clearTimeout(timer);
      if (e.isComposing) { reset(); return; }
      const value = field.value;
      if (value.endsWith('\n') && !shiftNewline &&
          ['insertLineBreak','insertParagraph','insertText'].includes(e.inputType)) {
        enqueue();
        return;
      }
      shiftNewline = false;
      const now = performance.now();
      const appended = value.length === previous.length + 1 && value.startsWith(previous) &&
        e.inputType === 'insertText';
      burst = appended ? (now - lastTime <= 65 ? burst + 1 : 1) : 0;
      lastTime = now;
      previous = value;
      // Fallback for fast scanners with NO suffix: only recognize complete DS
      // tracking/return formats. Manual typing and paste retain Enter/Add Codes.
      if (burst >= 5 && /^(?:DS\d{12,}|(?:RTS|RET)-\d+(?:-\d+)?)$/i.test(value)) {
        timer = setTimeout(() => {
          if (field.value === value) enqueue();
        }, 200);
      }
    });
    field.addEventListener('blur', reset);
  }

  phoneOpen?.addEventListener('click', () => {
    if(!window.DSOfficeScan || panel.dataset.closed==='1')return;
    phoneSession=true;
    window.DSOfficeScan.open({title:'Scan parcel',opener:phoneOpen,onCode:code=>{
      if(panel.dataset.closed==='1')return {accepted:false,message:'Already verified.'};
      if(failed||queue.length)return {accepted:false,message:'Pending scans must be retried before scanning more.'};
      return new Promise(resolve=>{
        queue.push({code,phone:true,resolve});updateQueue();pump();
      });
    }});
  });
  syncClosed(panel.dataset.closed==='1');
  bindScanner(inline, scanForm);
  bindScanner(input, document.getElementById('dsScannerForm'));
  document.getElementById('dsLiveOpen').addEventListener('click', () => {
    dialog.showModal();
    focusField(input);
  });
  document.getElementById('dsScanClose').addEventListener('click', () => dialog.close());
  const desktop = matchMedia('(pointer:fine) and (hover:hover)').matches;
  dialog.addEventListener('close', () => { if (desktop) focusField(inline); });
  if (desktop && document.activeElement === document.body) focusField(inline);
  retries.forEach(button => button.addEventListener('click', () => {
    failed = false; updateQueue(); pump(); focusField(dialog.open ? input : inline);
  }));
  // Prevent this browser from finalizing or clearing while its own scans have
  // not reached the shared draft. The server still checks the revision.
  document.addEventListener('submit', e => {
    const action = e.target.querySelector?.('input[name="action"]')?.value;
    if (!['confirm_create','confirm_sent','scan_clear','remove_scan'].includes(action)) return;
    if (queue.length) {
      e.preventDefault();
      e.stopImmediatePropagation();
      showFeedback(t('Wait for pending scans before confirming or clearing.'), 'error');
      return;
    }
    if (inline?.value.trim() || input?.value.trim()) {
      e.preventDefault();
      e.stopImmediatePropagation();
      showFeedback(t('Add the code in the scan field before continuing.'), 'error');
      focusField(dialog.open ? input : inline);
    }
  }, true);
  window.addEventListener('beforeunload', e => {
    if (queue.length || inline?.value.trim() || input?.value.trim()) { e.preventDefault(); e.returnValue = ''; }
  });
})();
