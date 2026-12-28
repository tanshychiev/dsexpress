// Test enhancement without a real browser: preserve the actual cells/form controls.
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const path=require('path');
class Element {
  constructor(tag,text='',dataset={}) {
    this.tag=tag;this.text=text;this.dataset=dataset;this.children=[];this.attrs={};
    this.colSpan=1;this.rowSpan=1;this.nodeType=1;this.isConnected=true;
    this.classes=new Set();this.events={};
    this.classList={contains:s=>this.classes.has(s),add:s=>this.classes.add(s),
      toggle:(s,on)=>on?this.classes.add(s):this.classes.delete(s)};
  }
  set className(s){this.classes=new Set(s.split(' '));}
  get textContent(){return this.text+this.children.map(c=>c.textContent).join(' ');}
  set textContent(v){this.text=v;this.children=[];}
  get cells(){return this.children;}
  append(c){c.parent=this;this.children.push(c);}
  setAttribute(k,v){this.attrs[k]=v;}
  getAttribute(k){return this.attrs[k]??null;}
  hasAttribute(k){return k in this.attrs;}
  addEventListener(k,f){this.events[k]=f;}
  matches(s){return s.split(',').some(q=>q==='table[data-ds-compact]'?this.tag==='table'&&!!this.dataset.dsCompact:
    q==='[data-ds-icon]'?!!this.dataset.dsIcon:q==='input[type=checkbox]'?this.tag==='input'&&this.type==='checkbox':
    q==='a[href]'?this.tag==='a'&&!!this.href:q===this.tag);}
  querySelectorAll(s){return this.children.flatMap(c=>[...(c.matches(s)?[c]:[]),...c.querySelectorAll(s)]);}
  querySelector(s){return this.querySelectorAll(s)[0]||null;}
  closest(s){return this.matches(s)?this:this.parent?.closest(s);}
}
const create=(tag,text='',dataset={})=>new Element(tag,text,dataset);
const headings=['track','hero','location','phone','price','cod','extra','action'];
function tableWithRows(){
  let table=create('table','',{dsCompact:'parcel',dsCompactKey:'test'});
  table.tHead={rows:[{cells:headings.map(r=>create('th',r,{dsRole:r}))}]};
  let row=create('tr');['DS123','My shop','PP','012345678','22','20','Detail',''].forEach(v=>row.append(create('td',v)));
  const btn=create('button','Remove',{dsIcon:'remove'});btn.type='submit';let removed=false;
  btn.addEventListener('click',()=>removed=true);
  const form=create('form');form.append(btn);row.cells[7].append(form);
  const error=create('tr');const a=create('td','Invalid tracking');a.colSpan=7;error.append(a);
  const b=create('td');b.append(create('button','Remove'));error.append(b);
  table.tBodies=[{rows:[row,error]}];row.parent=table;error.parent=table;
  return {table,row,error,btn,form,removed:()=>removed};
}
let first=tableWithRows(), observer;
const document={readyState:'complete',querySelectorAll:s=>[first.table],createElement:create,
  body:new Element('body'),documentElement:new Element('html')};
class Observer {constructor(cb){observer=cb;}observe(){}}
const script=fs.readFileSync(path.join(__dirname,'../../static/js/mobile_compact_v107.js'),'utf8');
vm.runInNewContext(script,{document,window:{},MutationObserver:Observer,queueMicrotask:f=>f()});
assert(first.table.classList.contains('ds-compact-ready'));
assert.strictEqual(first.row.cells.length,9);
assert.strictEqual(first.row.cells[0].dataset.dsCompactRole,'extra');
assert.strictEqual(first.row.cells[1].dataset.dsCompactRole,'hero');
assert.strictEqual(first.row.cells[4].dataset.dsCompactRole,'price');
assert(first.row.cells[4].classList.contains('ds-compact-detail'));
assert(first.row.cells[7].classList.contains('ds-compact-detail'));
assert.strictEqual(first.row.cells[7].children[0],first.form);
assert.strictEqual(first.form.children[0],first.btn);
assert.strictEqual(first.btn.type,'submit');
assert.strictEqual(first.btn.getAttribute('aria-label'),'Remove');
first.btn.events.click();assert(first.removed());
assert(first.error.classList.contains('ds-compact-exception'));
const more=first.row.cells[8].children[0];
assert.strictEqual(more.getAttribute('aria-expanded'),'false');
more.events.click();assert(first.row.classList.contains('ds-compact-expanded'));
assert.strictEqual(more.textContent,'See less');
const next=tableWithRows();
observer([{target:document.body,addedNodes:[next.table]}]);
assert(next.row.classList.contains('ds-compact-expanded'));
assert.strictEqual(next.row.cells[8].children[0].textContent,'See less');
observer([{target:next.row,addedNodes:[]}]);
assert.strictEqual(next.row.cells.length,9);
next.row.cells[8].children[0].events.click();
assert(!next.row.classList.contains('ds-compact-expanded'));


function batchTable() {
  const table=create('table','',{dsCompact:'batch',dsCompactKey:'deliverpp-list-1'});
  const hdr=['extra','batchid','date','extra','hero','status','extra','extra','extra','total','action','check'];
  table.tHead={rows:[{cells:hdr.map(r=>create('th',r,{dsRole:r}))}]};
  const selectAll=create('input');selectAll.type='checkbox';table.tHead.rows[0].cells[11].append(selectAll);
  const row=create('tr');['1','PP123','2026-12-28 14:45','admin','Pu Touch','CANCELLED','0','0','3','3','',''].forEach(v=>row.append(create('td',v)));
  const open=create('a','Open');open.href='/deliverpp/123/';open.setAttribute('data-ds-orders','');row.cells[10].append(open);
  const checkbox=create('input');checkbox.type='checkbox';checkbox.name='batch_ids';checkbox.value='123';row.cells[11].append(checkbox);
  const broken=create('tr');broken.append(create('td','Unexpected row')); // a malformed row must NOT uncompact valid cards.
  table.tBodies=[{rows:[row,broken]}];row.parent=table;broken.parent=table;
  return {table,row,broken,open,checkbox,selectAll};
}
const batch=batchTable();
observer([{target:document.body,addedNodes:[batch.table]}]);
assert(batch.table.classList.contains('ds-compact-ready'));
assert(batch.broken.classList.contains('ds-compact-exception'));
assert(batch.row.classList.contains('ds-compact-row'));
assert(batch.row.classList.contains('ds-compact-has-check'));
assert.strictEqual(batch.row.cells[4].dataset.dsCompactRole,'hero');
assert.strictEqual(batch.row.cells[2].dataset.dsCompactRole,'date');
assert.strictEqual(batch.row.cells[9].dataset.dsCompactRole,'total');
assert.strictEqual(batch.row.cells[11].children[0],batch.checkbox);
assert.strictEqual(batch.table.tHead.rows[0].cells[11].children[0],batch.selectAll);
assert(batch.row.cells[10].classList.contains('ds-compact-primary-only'));
const footer=batch.row.cells[12];
assert.strictEqual(footer.children.length,2);
assert.strictEqual(footer.children[1].href,batch.open.href);
assert.strictEqual(footer.children[1].textContent,'Orders →');
assert.strictEqual(batch.row.cells[10].children[0],batch.open);
const scan=tableWithRows();
scan.table.setAttribute('data-ds-show-track','');
observer([{target:document.body,addedNodes:[scan.table]}]);
assert(scan.table.classList.contains('ds-compact-scan'));
assert.strictEqual(scan.row.cells[0].dataset.dsCompactRole,'track');
assert(!scan.row.cells[7].classList.contains('ds-compact-detail'));
assert.strictEqual(scan.row.cells[7].children[0],scan.form);
console.log('PASS: fixed card roles, batch Orders, preserved original forms/checks, details, scan controls, live refresh and malformed-row isolation.');
