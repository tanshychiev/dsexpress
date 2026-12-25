(() => {
  function init() {
    if (!matchMedia('(max-width: 768px)').matches) return;
    document.querySelectorAll('main table, .content table, .computer-main table, body > table').forEach(table => {
      if (table.matches('[data-live-table]') || table.closest('.ds-mobile-table-scroll')) return;
      const parent = table.parentElement;
      if (!parent || parent.closest('[class*="table-wrap"],[class*="table-scroll"],.table-responsive,.overflow-x-auto,.table-container') || /auto|scroll/.test(getComputedStyle(parent).overflowX)) return;
      // Only add a scroll region if a data table actually overflows.
      if (table.scrollWidth <= parent.clientWidth + 2 && table.getBoundingClientRect().width <= parent.clientWidth + 2) return;
      const wrap = document.createElement('div');
      wrap.className = 'ds-mobile-table-scroll';
      wrap.tabIndex = 0;
      wrap.setAttribute('role','region');
      wrap.setAttribute('aria-label','Scrollable table');
      parent.insertBefore(wrap, table);
      wrap.append(table);
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
  addEventListener('resize', init);
})();
