(() => {
  'use strict';
  const dict = window.DS_KHMER_UI || {};
  const normalize = value => String(value).replace(/\s+/g, " ").trim().toLowerCase();
  window.dsUI = value => Object.prototype.hasOwnProperty.call(dict, normalize(value)) ? dict[normalize(value)] : value;
  document.addEventListener('click', event => {
    const button = event.target.closest('[data-ds-ui-lang]');
    if (!button) return;
    const lang = button.dataset.dsUiLang;
    if (lang !== 'km' && lang !== 'en') return;
    if (button.getAttribute('aria-pressed') === 'true') return;
    const suffix = '; path=/; max-age=31536000; SameSite=Lax' + (location.protocol === 'https:' ? '; Secure' : '');
    document.cookie = 'ds_language=' + lang + suffix;
    document.cookie = 'ds_shipper_lang=' + lang + suffix;
    // GET navigation rather than replaying a POST.
    location.replace(location.href);
  });
})();
