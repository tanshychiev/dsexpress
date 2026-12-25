(() => {
  'use strict';
  const t = window.dsUI || (v => v);
  const panel = document.getElementById('dsLivePanel');
  if (!panel) return;
  const status = document.getElementById('dsLiveStatus');
  const dialog = document.getElementById('dsScanDialog');
  const input = document.getElementById('dsBarcodeInput');
  const feedback = document.getElementById('dsScanFeedback');
  const pending = document.getElementById('dsScanPending');
  const retry = document.getElementById('dsScanRetry');
  const scanForm = document.querySelector('input[name="action"][value="scan_add"]')?.closest('form');
  const csrf = scanForm?.querySelector('[name="csrfmiddlewaretoken"]')?.value;
  const url = location.pathname;
  let revision = Number(panel.dataset.revision);
  let polling = false, sending = false, failed = false;
  const queue = [];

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
  labelRows();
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
    document.querySelectorAll('input[name="live_scan_revision"]').forEach(el => el.value = revision);
  }
  async function poll() {
    if (polling || document.hidden) return;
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
      connection('Live · synced to account', true);
    } catch (e) {
      connection('Not synced · reconnecting', false);
    } finally { polling = false; }
  }
  setInterval(poll, 1600);
  document.addEventListener('visibilitychange', poll);
  window.addEventListener('focus', poll);
  poll();

  function updateQueue() {
    pending.textContent = queue.length ? queue.length + ' ' + t('pending:') + ' ' + queue.slice(0, 4).join(', ') + (queue.length > 4 ? '…' : '') : '';
    retry.hidden = !failed;
  }
  async function pump() {
    if (sending || failed || !queue.length) return;
    sending = true;
    try {
      while(queue.length) {
        const code = queue[0];
        const body = new URLSearchParams({csrfmiddlewaretoken:csrf, action:'scan_add', scan_codes:code});
        const res = await fetch(url, {
          method:'POST', body, credentials:'same-origin', cache:'no-store',
          headers:{'X-DS-Live-Scan':'1','X-Requested-With':'XMLHttpRequest','Accept':'application/json'}
        });
        if (!res.headers.get('content-type')?.includes('application/json')) throw Error('Sign in again before retrying.');
        const result = await res.json();
        if (!res.ok || !result.ok) throw Error(result.message || 'Scan could not be saved.');
        queue.shift();
        feedback.textContent = '✓ ' + t('Received:') + ' ' + code;
        feedback.classList.remove('ds-scan-error');
        updateQueue();
        poll();
      }
    } catch(e) {
      failed = true;
      feedback.textContent = t('Not sent.') + ' ' + t(e.message) + ' ' + t('Pending codes are kept here.');
      feedback.classList.add('ds-scan-error');
      updateQueue();
    } finally { sending = false; }
  }
  document.getElementById('dsLiveOpen').addEventListener('click', () => {
    dialog.showModal();
    input.focus();
  });
  document.getElementById('dsScanClose').addEventListener('click', () => dialog.close());
  document.getElementById('dsScannerForm').addEventListener('submit', e => {
    e.preventDefault();
    const code = input.value.trim();
    if (!code) return;
    if (queue.length >= 200) { feedback.textContent = t('Pending queue full. Retry before scanning more.'); return; }
    queue.push(code);
    input.value = '';
    updateQueue();
    input.focus();
    pump();
  });
  retry.addEventListener('click', () => { failed = false; updateQueue(); pump(); input.focus(); });
  window.addEventListener('beforeunload', e => {
    if (queue.length) { e.preventDefault(); e.returnValue = ''; }
  });
})();
