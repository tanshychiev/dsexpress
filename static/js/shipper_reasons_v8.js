(() => {
  const khmer=n=>String(n).replace(/[0-9]/g,d=>'០១២៣៤៥៦៧៨៩'[Number(d)]);
  const labels={unreachable:'ភ្ញៀវខលមិនចូល',no_answer:'ភ្ញៀវខលមិនលើក',wrong_number:'លេខមិនត្រឹមត្រូវ',refused:'ឈប់យកហើយ',location:'ភ្ញៀវប្តូរទីតាំង'};
  document.querySelectorAll('[data-quick-reasons]').forEach(box=>{
    const date=box.querySelector('[name=reason_date]'),note=box.querySelector('[name=note]'),out=box.querySelector('[data-reason-preview]');
    function update(){
      const choice=box.querySelector('[name=reason_choice]:checked')?.value||'';
      const custom=choice==='date';date.closest('[data-reason-date]').hidden=!custom;date.required=custom;
      let base=labels[choice]||'';
      if(choice==='tomorrow')base=box.dataset.tomorrow;
      if(custom&&date.value){const [,month,day]=date.value.split('-');base='យក'+khmer(Number(day))+'ខែ'+khmer(Number(month));}
      const extra=note.value.trim();
      out.textContent=base?(base+(extra?' ព្រោះ '+extra:'')):extra;
      out.hidden=!out.textContent;
    }
    box.addEventListener('input',update);box.addEventListener('change',update);update();
    box.addEventListener('ds-reset-reason',()=>{box.querySelector('[name=reason_choice][value=""]').checked=true;date.value='';note.value='';update()});
  });
})();
