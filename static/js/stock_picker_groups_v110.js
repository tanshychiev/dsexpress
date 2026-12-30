(function(root){
  "use strict";
  const collator=new Intl.Collator(undefined,{numeric:true,sensitivity:"base"});
  const cmp=(a,b)=>collator.compare(String(a||""),String(b||""));
  function sections(products){
    const grouped=new Map(),standalone=[];
    for(const product of products){
      if(!product.parent_group_id&&!product.parent_group){standalone.push(product);continue;}
      const key=product.parent_group_id!=null?"id:"+product.parent_group_id:"name:"+product.parent_group;
      if(!grouped.has(key))grouped.set(key,{name:product.parent_group||"Product group",photo:product.parent_photo_url||"",products:[]});
      const group=grouped.get(key);group.products.push(product);
      if(!group.photo&&product.photo_url)group.photo=product.photo_url;
    }
    const result=Array.from(grouped.values()).sort((a,b)=>cmp(a.name,b.name));
    for(const group of result)group.products.sort((a,b)=>cmp(a.variant_name||a.name,b.variant_name||b.name)||cmp(a.sku,b.sku));
    if(standalone.length)result.push({name:"No parent",photo:"",products:standalone.sort((a,b)=>cmp(a.name,b.name)||cmp(a.sku,b.sku)),standalone:true});
    return result;
  }
  function heading(section){
    const div=document.createElement("div");div.className="ds-stock-picker-heading";
    if(section.photo){const img=document.createElement("img");img.src=section.photo;img.alt="";img.loading="lazy";div.append(img);}
    const title=document.createElement("strong");title.textContent=section.name;div.append(title);
    const count=document.createElement("small");count.textContent=section.products.length+(section.standalone?" products":" variants");div.append(count);
    return div;
  }
  function renderGoodsGrid(grid,products,cardHtml){
    grid.replaceChildren();
    for(const section of sections(products)){
      grid.append(heading(section));
      for(const row of section.products)grid.insertAdjacentHTML("beforeend",cardHtml(row));
    }
  }
  root.DSStockGroups={sections,heading,renderGoodsGrid};
})(typeof window!=="undefined"?window:globalThis);
