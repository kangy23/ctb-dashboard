/* The help window has its own input and never calls the console's submit/key
 * paths. Conversations live in this page only, one per selected session. */
(function () {
  'use strict';
  const threads = new Map();
  const byId = id => document.getElementById('tech-' + id);
  let dialog, target, input, send, reset, check, repair, active, lastBoard = '', catalogue = '';

  const pref = {provider:'claude',claude:'haiku',codex:'codex'};
  let providers, menus, share, edit, editor, changing = false, launching=false;
  const family=()=>pref.provider==='codex' ? 'Codex' : 'Claude';
  const choice=()=>pref[pref.provider];
  const modelLabel=()=>family()+' · '+menus.find(m=>!m.hidden).selectedOptions[0].textContent;
  function saveModel() {
    try { localStorage.setItem('ctb.help.model',JSON.stringify(pref)); } catch (_) {}
    if (active) { active.error=''; controls(); }
  }
  function modelControls() {
    const t=active;
    for (const b of providers) {
      b.setAttribute('aria-pressed',String(b.dataset.techProvider===pref.provider));
      b.disabled=!!t.pending || launching;
    }
    for (const menu of menus) {
      menu.hidden=menu.dataset.techModel!==pref.provider;
      menu.value=pref[menu.dataset.techModel];
      menu.disabled=!!t.pending || launching;
    }
    const recent=t.history.slice(-6);
    byId('share').hidden=!recent.length;
    share.checked=!!recent.length && (t.share[pref.provider] ?? recent.every(h=>h.provider===pref.provider));
    share.disabled=!!t.pending;
    byId('share').querySelector('span').textContent='이전 상담 '+recent.length+'개도 '+family()+'에 보내기';
    byId('privacy').textContent=changing ?
      family()+'에 변경 요청과 표시 설정만 보냅니다. 원래 대화와 작업 초안은 제외됩니다.' :
      family()+'에 상담 내용과 입력 상태를 보냅니다. 작업 화면과 초안은 제외됩니다.';
    byId('layout').hidden=!changing;
    byId('diagnosis').hidden=changing || !t.name;
    dialog.querySelector('.tech-target').hidden=changing;
    edit.setAttribute('aria-pressed',String(changing));
    edit.textContent=changing?'상담으로':'화면 수정';
    edit.disabled=!!t.pending || launching;
    editor.disabled=!!t.pending || launching;
    editor.textContent=launching?'여는 중…':'코드 수정 탭';
    input.placeholder=changing?'예) 글자는 크게, 결과 배경은 초록색으로':'문제가 생긴 상황을 적어 주세요';
    send.textContent=changing?'적용':'보내기';
  }
  function setupModels() {
    providers=Array.from(dialog.querySelectorAll('[data-tech-provider]'));
    menus=Array.from(dialog.querySelectorAll('[data-tech-model]'));
    share=byId('share').querySelector('input');
    edit=byId('edit');
    editor=byId('editor');
    try {
      const data=JSON.parse(localStorage.getItem('ctb.help.model')||'{}');
      if (data.provider==='codex') pref.provider='codex';
      for (const menu of menus) {
        const k=menu.dataset.techModel;
        if (Array.from(menu.options).some(o=>o.value===data[k])) pref[k]=data[k];
      }
    } catch (_) {}
    for (const b of providers) b.addEventListener('click',()=>{
      pref.provider=b.dataset.techProvider;
      saveModel();
    });
    for (const menu of menus) menu.addEventListener('change',()=>{
      pref[menu.dataset.techModel]=menu.value;
      saveModel();
    });
    share.addEventListener('change',()=>{ active.share[pref.provider]=share.checked; });
    edit.addEventListener('click',()=>{
      if (active?.pending) return;
      changing=!changing;
      active.error='';
      window.ctbAppearance.sync();
      render(active);
      if (changing) byId('log').parentElement.scrollTop=0;
    });
    editor.addEventListener('click',async()=>{
      if (launching || active.pending) return;
      const t=active, draft=input.value.trim() || t.history.slice(-1)[0]?.question || '';
      launching=true;
      t.error='';
      controls();
      try {
        const out=await request('/api/tech-help/editor',{model:choice()});
        if (!out.session || !window.ctbConsole?.openEditor) throw new Error('수정 탭을 열 수 없습니다.');
        if (dialog.open && t===active) {
          dialog.close();
          window.ctbConsole.openEditor(out.session,draft);
        } else {
          t.error='수정 탭이 열렸습니다. 탭 목록의 dashboard-edit을 확인하세요.';
        }
      } catch(err) { t.error=err.message; }
      finally { launching=false; controls(); }
    });
  }

  function thread(name) {
    if (!threads.has(name)) threads.set(name, {
      name, history: [], draft: '', pending: '', error: '', diagnosis: null,
      checkId: 0, checking: false, repairing: false, share:{},
    });
    return threads.get(name);
  }

  async function request(path, body) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), path === '/api/tech-help' ? 90000 : 18000);
    try {
      const response = await window.ctbControl.send(path, {
        method: body ? 'POST' : 'GET', signal: controller.signal,
        body: body ? JSON.stringify(body) : undefined,
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) {
        if (response.status === 403) throw new Error('대시보드 제어 토큰을 확인해 주세요.');
        throw new Error(typeof result.detail === 'string' ? result.detail : '요청에 실패했습니다. 잠시 뒤 다시 시도해 주세요.');
      }
      return result;
    } catch (err) {
      if (err.name === 'AbortError') throw new Error('응답 시간이 길어졌습니다. 상태를 다시 확인해 주세요.');
      if (err instanceof TypeError) throw new Error('대시보드에 연결할 수 없습니다. 네트워크를 확인해 주세요.');
      throw err;
    } finally {
      clearTimeout(timeout);
    }
  }

  function paintStatus() {
    const t = active, d = t.diagnosis, box = byId('diagnosis');
    box.hidden = changing || !t.name;
    check.hidden = !t.name;
    check.disabled = t.checking || t.repairing;
    repair.hidden = !d || d.reason !== 'copy_mode' || t.checking;
    repair.disabled = t.repairing;
    repair.textContent = t.repairing ? '해제 중…' : '복사 모드 해제';
    box.dataset.tone = !d ? '' : d.reason === 'ready' ? 'ok' : 'warn';
    let line = d ? d.message : '입력 상태를 확인하려면 새로고침 버튼을 누르세요.';
    if (d && d.selection) line += ' 해제하면 텍스트 선택이 풀립니다.';
    if (d && d.reason === 'ready') {
      const hints = {
        waiting: ' 선택이나 승인을 기다리고 있어요.',
        working: ' 현재 작업을 처리하고 있습니다.',
        context_limit: ' 대화의 길이 한도에 도달했습니다.',
        shell: ' 상담에는 비밀번호를 입력하지 마세요.',
        error: ' 실행 오류는 원래 창에서 확인해 주세요.',
      };
      line += hints[d.state] || '';
    }
    byId('condition').textContent = t.checking ? '입력 상태 확인 중…' : line;
  }

  async function diagnose(t, manual) {
    if (!t.name || t.repairing) return;
    if (!manual && !window.ctbControl.token({ silent: true })) return;
    const id = ++t.checkId;
    t.checking = true;
    if (t === active) paintStatus();
    try {
      const data = await request('/api/sessions/' + encodeURIComponent(t.name) + '/input-status');
      if (!data.reason || !data.message) throw new Error('입력 상태를 확인할 수 없습니다.');
      if (id === t.checkId) t.diagnosis = data;
    } catch (err) {
      if (id === t.checkId) t.diagnosis = { reason: 'failed', message: err.message };
    } finally {
      if (id === t.checkId) t.checking = false;
      if (t === active) paintStatus();
    }
  }

  async function release() {
    const t = active, d = t.diagnosis;
    if (t.checking || t.repairing || !d || d.reason !== 'copy_mode') return;
    t.repairing = true;
    paintStatus();
    try {
      const data = await request('/api/sessions/' + encodeURIComponent(t.name) + '/resume-input', { pane: d.pane });
      if (!data.reason) throw new Error('해제 결과를 확인하지 못했습니다. 입력 상태를 다시 확인해 주세요.');
      if (data.reason === 'ready') {
        data.message = '복사 모드를 해제했습니다. 작업창에 남은 글을 확인한 뒤 직접 보내 주세요.';
      }
      t.diagnosis = data;
      window.dispatchEvent(new CustomEvent('ctb:input-resumed', { detail: { name: t.name, ready: data.reason === 'ready' } }));
    } catch (err) {
      t.diagnosis = { reason: 'failed', message: err.message };
    } finally {
      t.repairing = false;
      if (t === active) paintStatus();
    }
  }

  // Do not switch the work tab when a reply arrives while help is closed.
  function markReplies() {
    const unread = Array.from(threads.values()).some(t => t.unread);
    for (const button of document.querySelectorAll('#btn-tech-help,[data-tech-help]')) {
      button.toggleAttribute('data-help-unread', unread);
      button.title = unread ? '기술 상담에 새 답변이 있습니다' : '기술 문제 상담 및 입력 상태 점검';
    }
    for (const option of target.options) {
      const t = threads.get(option.value);
      option.textContent = (t && t.unread ? '● ' : '') + option.textContent.replace(/^● /, '');
    }
  }

  function controls() {
    modelControls();
    send.disabled = launching || !!active.pending || !input.value.trim() || input.value.length > input.maxLength;
    reset.hidden = !active.history.length;
    reset.disabled = !!active.pending;
    const problem = input.value.length > input.maxLength ? '질문을 3,000자 이내로 줄여 주세요.' : active.error;
    byId('error').hidden = !problem;
    byId('error').textContent = problem;
  }

  function render(t) {
    if (t !== active) return;
    const log = byId('log');
    const bubble = (role, text, label) => {
      const item = document.createElement('div');
      item.className = 'tech-' + role;
      item.textContent = text;
      if (label) item.dataset.by=label;
      log.appendChild(item);
    };
    log.replaceChildren();
    for (const turn of t.history) {
      bubble('user', turn.question);
      bubble('answer', turn.answer, turn.label);
    }
    if (t.pending) {
      bubble('user', t.pending);
      bubble('pending', '답변을 작성하고 있어요…');
    }
    byId('welcome').hidden = changing || !!log.childElementCount;
    if (input.value !== t.draft) input.value = t.draft;
    controls();
    paintStatus();
    const scroll = log.parentNode;
    scroll.scrollTop = scroll.scrollHeight;
  }

  async function submit(e) {
    e.preventDefault();
    const t = active;
    const question = input.value.trim();
    if (t.pending || !question || question.length > input.maxLength) return;
    const provider=pref.provider, model=choice(), label=modelLabel(), makingEdit=changing;
    const history=share.checked ? t.history.slice(-6).map(({question,answer})=>({question,answer})) : [];
    const appearance=makingEdit ? window.ctbAppearance.current() : null;
    t.pending = question;
    t.draft = '';
    t.error = '';
    render(t);
    input.focus({ preventScroll: true });
    try {
      const data = await request('/api/tech-help', {
        session: t.name || null, question, history,
        ...(model==='haiku'?{}:{model}),
        ...(makingEdit?{edit:true,appearance}:{}),
      });
      if (!data.answer) throw new Error('답변을 받지 못했습니다. 다시 보내 주세요.');
      let answer=data.answer;
      if (makingEdit && data.changes && Object.keys(data.changes).length) {
        const now=window.ctbAppearance.current();
        if (Object.keys(data.changes).some(k=>now[k]!==appearance[k])) {
          answer+='\n그동안 직접 변경한 설정이 있어 자동 적용하지 않았습니다.';
        } else if (window.ctbAppearance.update(data.changes)) {
          answer+='\n'+byId('applied').textContent;
        } else answer+='\n설정에 없는 항목은 적용하지 않았습니다.';
      }
      t.history.push({ question, answer, provider, label });
      delete t.share[provider==='claude'?'codex':'claude'];
      t.unread = !dialog.open || t !== active;
      markReplies();
    } catch (err) {
      t.error = err.message;
      t.draft = question + (t.draft ? '\n' + t.draft : '');
    } finally {
      t.pending = '';
      render(t);
    }
  }

  function select(name) {
    active = thread(name);
    active.unread = false;
    markReplies();
    if (!active.repairing) active.diagnosis = null;
    render(active);
    diagnose(active, false);
  }

  function fit() {
    if (!dialog.open) return;
    const vv = window.visualViewport;
    const height = vv ? vv.height : window.innerHeight;
    dialog.style.setProperty('--help-vh', height + 'px');
    dialog.style.setProperty('--help-top', (vv ? vv.offsetTop : 0) + 'px');
    dialog.classList.toggle('tech-short', height < 500);
  }

  function catalogueKey() {
    const ranks = window.ctbQueueOf || {};
    return JSON.stringify((window.ctbSessionAll || []).map(s => [s.name, ranks[s.name]]));
  }

  function populate(name) {
    catalogue = catalogueKey();
    const sessions = window.ctbSessionAll || [];
    target.replaceChildren(new Option('대시보드 전체', ''));
    for (const s of sessions) {
      const rank = (window.ctbQueueOf || {})[s.name];
      const title = s.name.replace(/^claude[_-]/, 'Claude · ').replace(/^codex[_-]/, 'Codex · ');
      target.add(new Option((rank ? '★' + rank + '  ' : '') + title, s.name));
    }
    // Keep a previously opened conversation reachable after its tab closes.
    for (const key of new Set([name, ...threads.keys()])) {
      if (key && !sessions.some(s => s.name === key)) target.add(new Option(key, key));
    }
    target.value = name;
  }

  function open(name) {
    if (dialog.open) return;
    const fromBoard = !name;
    changing = false;
    const waiting = Array.from(threads.values()).find(t => t.unread);
    populate(name || (waiting ? waiting.name : lastBoard));
    target.onchange = () => {
      if (fromBoard) lastBoard = target.value;
      select(target.value);
    };
    dialog.showModal();
    fit();
    select(target.value);
    if (!window.matchMedia('(pointer: coarse)').matches) input.focus({ preventScroll: true });
  }

  function init() {
    dialog = document.getElementById('ctb-tech-help');
    const launch = document.getElementById('btn-tech-help');
    if (typeof acquireVsCodeApi === 'function') { launch.hidden = true; return; }
    target = byId('session');
    input = byId('question');
    send = byId('send');
    reset = byId('reset');
    check = byId('check');
    repair = byId('repair');
    setupModels();
    launch.addEventListener('click', () => open(''));
    // A direct link can open before the first session list arrives.
    window.addEventListener('ctb:sessions', () => {
      if (!dialog.open || !active) return;
      if (catalogue !== catalogueKey()) {
        populate(active.name);
        markReplies();
      }
    });
    byId('close').addEventListener('click', () => dialog.close());
    check.addEventListener('click', () => diagnose(active, true));
    repair.addEventListener('click', release);
    reset.addEventListener('click', () => {
      if (!active.pending && window.confirm('이 창의 기술 상담 대화만 지울까요?')) {
        active.history = [];
        active.share = {};
        active.error = '';
        render(active);
      }
    });
    dialog.querySelectorAll('.tech-prompts button').forEach(button => {
      button.addEventListener('click', () => {
        const text = button.textContent;
        const sample = Array.from(dialog.querySelectorAll('.tech-prompts button'))
          .some(b => input.value.trim() === b.textContent + '.');
        if (!input.value.trim() || sample) input.value = text + '. ';
        else if (!input.value.includes(text)) input.value += '\n' + text + '. ';
        active.draft = input.value;
        controls();
        input.focus();
      });
    });
    input.addEventListener('input', () => { active.draft = input.value; controls(); });
    byId('form').addEventListener('submit', submit);
    // Keep the console's global digit, Esc, paste and send shortcuts asleep.
    for (const event of ['keydown', 'keyup', 'paste', 'copy', 'drop'])
      dialog.addEventListener(event, e => e.stopPropagation());
    input.addEventListener('keydown', e => {
      if (e.key !== 'Enter' || e.shiftKey || e.isComposing || e.keyCode === 229) return;
      e.preventDefault();
      if (!e.repeat && !send.disabled) byId('form').requestSubmit();
    });
    if (window.location.hash === '#tech-help') open('');
    window.addEventListener('hashchange', () => {
      if (window.location.hash === '#tech-help') open('');
    });
    window.addEventListener('resize', fit);
    if (window.visualViewport) {
      window.visualViewport.addEventListener('resize', fit);
      window.visualViewport.addEventListener('scroll', fit);
    }
  }

  window.ctbTechHelp = { open };
  document.addEventListener('DOMContentLoaded', init);
})();
