/* Local, reversible display settings. A response can only select one of
 * these exact values, never CSS, HTML, a selector, a URL, or a script. */
(function () {
  'use strict';
  const fields = {
    theme: ['테마',{light:'밝게',dark:'어둡게',parchment:'양피지'}],
    size: ['글자 크기',{small:'작게',normal:'보통',large:'크게',larger:'더 크게'}],
    spacing: ['줄 간격',{compact:'좁게',normal:'보통',relaxed:'넓게'}],
    answer: ['결과 배경',{default:'기본',green:'초록',blue:'파랑',amber:'노랑',purple:'보라'}],
    side: ['질문창 너비',{narrow:'좁게',normal:'보통',wide:'넓게'}],
    busy: ['작업 탭 회색',{soft:'약하게',normal:'보통',strong:'진하게'}]
  };
  const defaults = {size:'normal',spacing:'normal',answer:'default',side:'normal',busy:'normal'};
  const key = 'ctb.display.v1';
  const inputs = {}, history=[];
  const get = id=>document.getElementById('tech-'+id);
  let saved = {...defaults};
  const valid = (k,v) => typeof v==='string' && Object.hasOwn(fields,k) && Object.hasOwn(fields[k][1],v);
  function load() {
    try {
      const data=JSON.parse(localStorage.getItem(key)||'{}');
      for (const k of Object.keys(defaults)) saved[k]=valid(k,data?.[k]) ? data[k] : defaults[k];
    } catch (_) {}
  }
  function current() {
    return {...saved, theme: window.ctbThemeChoice?.current() || 'light'};
  }
  function display() {
    const html=document.documentElement;
    for (const k of Object.keys(defaults)) {
      const attr='data-ctb-'+k;
      if (saved[k]===defaults[k]) html.removeAttribute(attr);
      else html.setAttribute(attr,saved[k]);
    }
    sync();
  }
  function sync() {
    const state=current();
    for (const key of Object.keys(inputs)) inputs[key].value=state[key];
    if (get('undo')) get('undo').disabled=!history.length;
  }
  function update(values,undo=false) {
    const before=current();
    const entries=Object.entries(values || {});
    if (!entries.length || !entries.every(([k,v])=>valid(k,v))) return false;
    const change=entries.filter(([k,v])=>before[k]!==v);
    if (!change.length) { get('applied').textContent='이미 선택한 설정입니다.'; return true; }
    if (!undo) {
      history.push(Object.fromEntries(change.map(([k])=>[k,before[k]])));
      if (history.length>30) history.shift();
    }
    for (const [k,v] of change) {
      if (k==='theme') window.ctbThemeChoice?.set(v);
      else saved[k]=v;
    }
    display();
    try { localStorage.setItem(key,JSON.stringify(saved)); } catch (_) {}
    get('applied').textContent=(undo?'되돌림 · ':'적용됨 · ')+change.map(([k,v])=>fields[k][0]+' '+fields[k][1][v]).join(' · ');
    window.dispatchEvent(new Event('resize'));
    return true;
  }
  load();
  display();
  document.addEventListener('DOMContentLoaded',()=>{
    const host=get('fields');
    if (!host) return;
    for (const [k,[label,options]] of Object.entries(fields)) {
      const row=document.createElement('label');
      row.textContent=label;
      const menu=document.createElement('select');
      menu.dataset.appearance=k;
      menu.setAttribute('aria-label',label);
      for (const [v,text] of Object.entries(options)) menu.add(new Option(text,v));
      menu.addEventListener('change',()=>update({[k]:menu.value}));
      inputs[k]=menu;
      row.appendChild(menu);
      host.appendChild(row);
    }
    get('undo').addEventListener('click',()=>{ if (history.length) update(history.pop(),true); sync(); });
    get('defaults').addEventListener('click',()=>update({...defaults,theme:matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'}));
    document.addEventListener('ctb-theme',sync);
    window.addEventListener('storage',e=>{ if (e.key===key) { load(); display(); } });
    sync();
  });
  window.ctbAppearance={current,update,sync};
})();
