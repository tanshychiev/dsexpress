(function(){
 "use strict";
 const form=document.getElementById("variantSplitForm");if(!form)return;
 const available=Number(form.dataset.available),rows=document.getElementById("vs-rows"),add=document.getElementById("vs-add"),save=document.getElementById("vs-save"),error=document.getElementById("vs-error"),parent=document.getElementById("vs-parent"),name=document.getElementById("vs-parent-name");
 const norm=s=>s.trim().replace(/\s+/g," ").toLowerCase();
 function sync(){
  let sum=0,filled=0,issue="";const seen=new Set();
  Array.from(rows.children).forEach(row=>{
   const label=norm(row.querySelector(".vs-label").value),raw=row.querySelector(".vs-qty").value,q=Number(raw);
   if(!label&&!raw)return;
   if(!label||!raw||!Number.isSafeInteger(q)||q<=0||q>2147483647){issue="Enter a variant name and a positive whole quantity.";return;}
   if(seen.has(label)){issue="Variant names must be different.";return;}
   seen.add(label);sum+=q;filled++;
  });
  if(sum>available)issue="The transfer exceeds available stock.";
  if(available<=0)issue="No available stock to split.";
  if(parent&&name){name.disabled=parent.value!=="new";document.getElementById("vs-parent-name-wrap").hidden=name.disabled;if(!name.disabled&&!name.value.trim())issue="Enter a parent product name.";}
  document.getElementById("vs-total").textContent=sum;
  document.getElementById("vs-remainder").textContent=available-sum;
  document.getElementById("vs-remainder").classList.toggle("vs-red",sum>available);
  error.hidden=!issue;error.textContent=issue;
  add.disabled=rows.children.length>=50;
  save.disabled=!!issue||!filled;
  return !save.disabled;
 }
 add.onclick=()=>{if(rows.children.length>=50)return;rows.append(document.getElementById("vs-row-template").content.cloneNode(true));rows.lastElementChild.querySelector("input").focus();sync();};
 rows.addEventListener("click",e=>{const button=e.target.closest(".vs-remove");if(!button)return;const row=button.closest(".vs-row");if(rows.children.length===1){row.querySelectorAll("input").forEach(input=>input.value="");}else row.remove();sync();});
 form.addEventListener("input",sync);form.addEventListener("change",sync);
 form.addEventListener("submit",e=>{if(!sync())e.preventDefault();else{save.disabled=true;save.textContent="Saving…";}});
 sync();
})();
