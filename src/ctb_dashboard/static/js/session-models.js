/* Pick a live model. A click posts a validated identifier, never a draft or a key. */
(function () {
  'use strict';
  let close = null;
  const busy = new Set();
  function node(parent, tag, name, label) {
    const el = document.createElement(tag);
    el.className = name;
    if (tag === 'button') el.type = 'button';
    if (label) el.textContent = label;
    parent.appendChild(el);
    return el;
  }
  function attach(button, current, status, blocked) {
    button.setAttribute('aria-haspopup','dialog');
    button.setAttribute('aria-expanded','false');
    button.setAttribute('aria-controls','ctb-model-menu');
    button.addEventListener('click', async e => {
      e.stopPropagation();
      if (close) { close(true); return; }
      const name = current();
      if (!name || busy.has(name)) return;
      const path = '/api/sessions/'+encodeURIComponent(name)+'/models';
      const panel = node(document.getElementById('ctb-console'),'div','cm-popup');
      panel.id = 'ctb-model-menu';
      panel.dataset.modelMenu = '';
      panel.setAttribute('role','dialog');
      panel.setAttribute('aria-label','이 탭의 모델 선택');
      button.setAttribute('aria-expanded','true');
      const top = node(panel,'div','cm-head');
      const title = node(top,'strong','cm-name','모델 선택');
      const exit = node(top,'button','cm-exit','×');
      exit.setAttribute('aria-label','모델 목록 닫기');
      const hint = node(panel,'p','cm-hint','사용 가능한 모델을 확인하고 있습니다.');
      hint.setAttribute('role','status');
      const list = node(panel,'div','cm-list');
      const valid = () => panel.isConnected && current() === name;
      function place() {
        if (!valid()) return;
        const r = button.getBoundingClientRect();
        const y = Math.min(Math.max(6, r.bottom+6), Math.max(6, window.innerHeight-280));
        panel.style.top = y+'px';
        panel.style.maxHeight = (window.innerHeight-y-8)+'px';
        panel.style.left = Math.max(8,Math.min(r.left-68,window.innerWidth-panel.offsetWidth-8))+'px';
      }
      function away(ev) {
        if (!button.contains(ev.target) && !panel.contains(ev.target)) dismiss(false);
      }
      function onKey(ev) {
        if (ev.key === 'Escape') {
          ev.preventDefault();
          ev.stopImmediatePropagation();
          dismiss(true);
        } else if (ev.key === 'Tab') {
          const items = Array.from(panel.querySelectorAll('button:enabled,select:enabled'));
          if (ev.shiftKey && document.activeElement === exit) {
            ev.preventDefault(); items[items.length-1].focus();
          } else if (!ev.shiftKey && document.activeElement === items[items.length-1]) {
            ev.preventDefault(); exit.focus();
          }
        }
      }
      function dismiss(restore) {
        if (close !== dismiss) return;
        close = null;
        document.removeEventListener('pointerdown',away,true);
        window.removeEventListener('keydown',onKey,true);
        window.removeEventListener('resize',place);
        button.setAttribute('aria-expanded','false');
        panel.remove();
        if (restore && current() === name) button.focus({preventScroll:true});
      }
      close = dismiss;
      exit.addEventListener('click',() => dismiss(true));
      document.addEventListener('pointerdown',away,true);
      window.addEventListener('keydown',onKey,true);
      window.addEventListener('resize',place);
      place();
      exit.focus({preventScroll:true});
      const error = msg => {
        if (valid()) { hint.textContent = msg; hint.classList.add('cm-error'); }
        else if (current() === name) status(msg,'var(--con-err)');
      };
      function confirmModel(id) {
        const item={id,label:id[0].toUpperCase()+id.slice(1)};
        hint.textContent='Claude가 대화 기록을 다시 읽어 다음 응답이 느려지고 토큰을 더 사용할 수 있습니다.';
        list.replaceChildren();
        const yes=node(list,'button','cm-model',item.label+'로 변경');
        yes.dataset.confirmModel=id;
        const no=node(list,'button','cm-model','취소하고 현재 모델 유지');
        no.dataset.cancelModel=id;
        yes.addEventListener('click',()=>choose(item,null,'confirm'));
        no.addEventListener('click',()=>choose(item,null,'cancel'));
        place();
      }
      async function choose(item, effort, resolve) {
        if (!valid() || busy.has(name)) return;
        const body = {model:item.id};
        if (effort) body.effort = effort;
        if (resolve) body.resolve = resolve;
        busy.add(name);
        list.querySelectorAll('select,button').forEach(el => el.disabled = true);
        hint.classList.remove('cm-error');
        hint.textContent = item.label+' 적용 중…';
        try {
          const res = await window.ctbControl.send(path,{method:'POST',body:JSON.stringify(body)});
          const data = await res.json().catch(()=>({}));
          if (name !== current()) return;
          if (!res.ok) {
            if (blocked(name,data)) { dismiss(false); return; }
            const msg = data.message || data.detail;
            error(typeof msg === 'string' ? msg : '지금은 모델을 바꿀 수 없습니다. 탭 상태를 확인해 주세요.');
            return;
          }
          if (data.pending) {
            if (valid()) confirmModel(data.pending);
            status('모델 전환 확인이 필요합니다. 모델 버튼에서 선택해 주세요.','var(--con-warn)');
            return;
          }
          if (data.cancelled) {
            dismiss(true);
            status('현재 모델을 유지했습니다.','var(--con-muted)');
            return;
          }
          if (!data.submitted) { error('명령이 입력칸에 남아 있습니다. 터미널을 확인해 주세요.'); return; }
          dismiss(true);
          status(data.applied ? item.label+(data.effort?' · '+data.effort:'')+' 적용됨'
            : item.label+' 변경 요청을 보냈습니다. 탭에서 적용 여부를 확인해 주세요.',
            data.applied ? 'var(--con-ok)' : 'var(--con-muted)');
        } catch (_) {
          error('연결이 끊어졌습니다. 탭에서 모델을 확인해 주세요.');
        } finally {
          busy.delete(name);
          list.querySelectorAll('select,button').forEach(el => el.disabled = false);
        }
      }
      try {
        const res = await window.ctbControl.send(path,{cache:'no-store'});
        const data = await res.json();
        if (!valid()) return;
        if (!res.ok || !Array.isArray(data.models)) { error('이 탭의 모델을 불러오지 못했습니다.'); return; }
        const codex = data.provider === 'codex';
        title.textContent = (codex ? 'Codex' : 'Claude')+' · 이 탭의 모델';
        hint.textContent = codex ? '오른쪽에서 추론 강도를 고른 뒤 모델 이름을 누르세요.' : '이름을 누르면 지금 대화에서 모델을 변경합니다.';
        if (data.pending) { confirmModel(data.pending); return; }
        if (!data.models.length) { error('목록이 비어 있습니다. Codex에 로그인한 뒤 다시 열어 주세요.'); return; }
        for (const item of data.models) {
          const selected = item.id === data.current;
          const row = node(list,'div','cm-row');
          const btn = node(row,'button','cm-model',item.label);
          btn.dataset.modelId = item.id;
          if (selected) {
            btn.setAttribute('aria-current','true');
            node(btn,'span','cm-current','현재');
          }
          let picker;
          if (item.efforts?.length) {
            picker = node(row,'select','cm-effort');
            picker.setAttribute('aria-label', item.label+' 추론 강도');
            picker.add(new Option('기본',''));
            for (const value of item.efforts) picker.add(new Option(value,value));
            if (selected && item.efforts.includes(data.effort)) picker.value=data.effort;
            picker.addEventListener('change',()=>{ hint.textContent = item.label+' 이름을 누르면 선택한 강도로 적용합니다.'; });
          }
          btn.addEventListener('click',()=>choose(item,picker?.value));
        }
        place();
      } catch (_) { if (valid()) error('모델 목록을 불러오지 못했습니다. 다시 열어 주세요.'); }
    });
  }
  window.ctbSessionModels = {attach, close:()=>close?.(false), isOpen:()=>!!close};
})();
