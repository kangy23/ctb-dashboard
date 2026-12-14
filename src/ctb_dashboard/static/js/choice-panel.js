/* Questions from the agent go back to that session. This panel never sends
 * an ordinary terminal line or touches the user's main composer. */
(function () {
  'use strict';
  function make(host, tag, cls, value) {
    const node = document.createElement(tag);
    node.className = cls;
    if (value != null) node.textContent = value;
    if (tag === 'button') node.type = 'button';
    host.appendChild(node);
    return node;
  }
  const norm = value => value.trim().replace(/\s+/gu,' ');
  function attach({side, tail, open, changed, post}) {
    const panel = side.querySelector('.cq-panel'), list = panel.querySelector('.cq-cards');
    const bar = document.createElement('button');
    bar.type = 'button';
    bar.className = 'cq-bar';
    bar.hidden = true;
    bar.setAttribute('aria-controls','cr-side');
    bar.setAttribute('aria-expanded','false');
    const count = make(bar,'strong','cq-count');
    const summary = make(bar,'span','cq-summary');
    make(bar,'span','cq-go','선택하기 ›');
    const more = side.querySelector('.cq-more');
    let session = '', items = [], signature = '', marked = [];
    const selections = new Map(), sent = new Set();
    let pending = null, lastChooser = '', terminalLines = [];
    const key = id => JSON.stringify([session,id]);
    const jump = (id, index) => {
      if (!items.some(q=>q.id===id)) return;
      if (Number.isInteger(index) && !pending) selections.set(key(id),index);
      open();
      paintButtons();
      const card = Array.from(list.children).find(node=>node.dataset.id===id);
      if (!card) return;
      card.scrollIntoView({block:'nearest'});
      const focus = card.querySelector('[aria-pressed=true]') || card.querySelector('button');
      focus?.focus({preventScroll:true});
    };
    const grouped = make(panel,'button','cq-batch');
    grouped.hidden=true;
    grouped.addEventListener('click',()=>{
      const chosen = items.filter(q=>selections.has(key(q.id))).slice(0,12);
      if (chosen.length>1) answer(chosen[0],list.querySelector('[data-id="'+chosen[0].id+'"]'),chosen.slice(1));
    });
    const toggle = () => {
      open(true);
      if (!panel.hidden) list.scrollTop=0;
    };
    bar.addEventListener('click',toggle);
    more.addEventListener('click',toggle);
    function paintButtons() {
      const total = items.filter(q=>selections.has(key(q.id))).length;
      grouped.hidden = total<2;
      grouped.disabled = !!pending;
      grouped.textContent = '선택한 답 '+total+'개 함께 보내기';
      for (const card of list.querySelectorAll('.cq-card')) {
        const id = card.dataset.id, value = selections.get(key(id));
        for (const [i,b] of Array.from(card.querySelectorAll('.cq-option')).entries()) {
          b.disabled = !!pending;
          b.setAttribute('aria-pressed', String(i===value));
        }
        const action = card.querySelector('.cq-send');
        action.disabled = !!pending || value==null;
        action.textContent = pending===key(id) ? '보내는 중…' : '답변 보내기';
      }
    }
    async function answer(q, card, extra=[]) {
      const name = session, id = q.id, k = key(id), option = selections.get(k);
      if (pending || !name || sent.has(k) || !q.options[option] || !items.some(row=>row.id===id)) return;
      const error = card.querySelector('.cq-error');
      error.textContent = '';
      pending = k;
      paintButtons();
      try {
        const bundle = extra.map(row=>({id:row.id,option:selections.get(key(row.id))}));
        const notice = await post(name,id,option,bundle);
        for (const row of [q,...extra]) {
          const ref = JSON.stringify([name,row.id]);
          if (name.startsWith('codex') || (session===name && lastChooser===row.id)) sent.add(ref);
          selections.delete(ref);
        }
        if (sent.size>100) sent.delete(sent.values().next().value);
        if (name===session) {
          show(items, true);
          mark(terminalLines);
          panel.querySelector('.cq-notice').textContent = notice;
          if (side.isConnected && !panel.hidden) side.querySelector('.cr-close').focus({preventScroll:true});
        }
      } catch(err) {
        if (session===name) {
          const current = Array.from(list.children).find(n=>n.dataset.id===id);
          const target = current?.querySelector('.cq-error') || panel.querySelector('.cq-notice');
          target.textContent = err.message;
        }
      } finally {
        if (pending===k) pending = null;
        paintButtons();
      }
    }
    function render() {
      const top = list.scrollTop;
      list.replaceChildren();
      for (const q of items) {
        const card = make(list,'section','cq-card');
        card.dataset.id = q.id;
        if (q.time) {
          const when = new Date(q.time);
          make(card,'div','cq-time',when.toLocaleTimeString('ko-KR',{hour:'2-digit',minute:'2-digit'}));
        }
        const title = make(card,'h3','cq-title',q.title);
        const options = make(card,'div','cq-options');
        options.setAttribute('role','group');
        options.setAttribute('aria-label',title.textContent);
        q.options.forEach((text,i)=>{
          const button = make(options,'button','cq-option');
          make(button,'span','cq-number',String(i+1)).setAttribute('aria-hidden','true');
          make(button,'span','cq-text',text);
          button.addEventListener('click',()=>{
            if (selections.get(key(q.id))===i) selections.delete(key(q.id));
            else selections.set(key(q.id),i);
            card.querySelector('.cq-error').textContent = '';
            paintButtons();
          });
        });
        make(card,'div','cq-error').setAttribute('role','alert');
        make(card,'button','cq-send').addEventListener('click',()=>answer(q,card));
      }
      if (!items.length) make(list,'div','cr-empty','현재 답할 질문이 없습니다.');
      paintButtons();
      list.scrollTop=top;
    }
    function unmark() {
      for (const el of marked) {
        for (const name of ['data-cq-id','data-cq-option','data-cq-queue','aria-label','role','tabindex','title']) el.removeAttribute(name);
      }
      marked = [];
    }
    // Only make an entire, matching question block interactive. An ordinary
    // bullet list, output from a command, or an old prompt has no action.
    function mark(lines) {
      unmark();
      terminalLines = lines;
      if (!items.length || !session.startsWith('codex')) return;
      // The Codex TUI can fold several questions into one queue line.
      // This only opens the latest *confirmed* questions. It never takes
      // options from terminal text or sends a key into a native prompt.
      let queue = -1;
      for (let i=0;i<lines.length;i++) {
        const text=norm(lines[i]).replace(/^[›•·▶▸]\s*/u,'');
        const header = /^queued follow[- ]up inputs?(?:\s*[:·(].*)?$/iu.test(text);
        if (header) queue=i;
        const badge=/^\?\s*(\d{1,2})\s*questions?\b/iu.exec(text);
        const tooltip=/^(?:[·•(\[]|$|press |enter |tab |ctrl|alt|\?|\d+ pending)/iu;
        const near=queue>=0 && i-queue<=5;
        if (!header && (!badge || !Number(badge[1]) || (!near && !tooltip.test(text.slice(badge[0].length).trim())))) continue;
        const el=tail.children[i];
        if (!el || el.hasAttribute('data-hidden-inputbox') || el.querySelector('a,[data-pending-text]')) continue;
        el.dataset.cqQueue = String(Math.min(Number(badge?.[1])||items.length,items.length));
        el.setAttribute('role','button');
        el.tabIndex=0;
        el.title='대기 중인 질문과 선택지 열기';
        el.setAttribute('aria-label','답할 질문 '+el.dataset.cqQueue+'개와 선택지 열기');
        marked.push(el);
      }
      const seen = new Set();
      for (let n=lines.length-1; n>=0; --n) {
        const m = /^\?\s+(.+)/u.exec(lines[n]);
        if (!m) continue;
        const title = norm(m[1]);
        const q = items.find(row=>!seen.has(row.id) && row.title===title);
        if (!q) continue;
        const targets = [n];
        let j=n+1;
        for (const option of q.options) {
          while (j<lines.length && !lines[j].trim()) j++;
          const bullet = /^\s+•\s+(.+)/u.exec(lines[j]||'');
          if (!bullet || norm(bullet[1])!==option) break;
          targets.push(j++);
        }
        if (targets.length!==q.options.length+1) continue;
        seen.add(q.id);
        targets.forEach((line,i)=>{
          const row=tail.children[line];
          if (!row || row.querySelector('a,[data-pending-text]') || row.hasAttribute('data-hidden-inputbox')) return;
          row.dataset.cqId = q.id;
          if (i) row.dataset.cqOption = String(i-1);
          row.setAttribute('role','button');
          row.tabIndex=0;
          row.title=i?'이 답 선택하기':'질문과 선택지 보기';
          marked.push(row);
        });
      }
    }
    function activate(e) {
      const row = e.target.closest?.('[data-cq-id],[data-cq-queue]');
      if (!row || window.getSelection()?.isCollapsed===false) return;
      if (e.type==='keydown' && (!['Enter',' '].includes(e.key) || e.repeat || e.isComposing)) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      if (row.dataset.cqQueue) {
        open();
        list.scrollTop=0;
        const first=list.querySelector('.cq-option');
        if (first) first.focus({preventScroll:true});
        return;
      }
      jump(row.dataset.cqId, row.dataset.cqOption==null ? null : Number(row.dataset.cqOption));
    }
    tail.addEventListener('click',activate,true);
    tail.addEventListener('keydown',activate,true);
    function show(next, afterSend=false) {
      if (session.startsWith('claude') && !afterSend && lastChooser !== (next[0]?.id || '')) {
        // The same question can be asked again later in a Claude console.
        if (lastChooser) {
          sent.delete(key(lastChooser));
          selections.delete(key(lastChooser));
        }
        lastChooser = next[0]?.id || '';
      }
      const visible = next.filter(q=>q && q.id && q.title && q.options?.length && !sent.has(key(q.id)));
      const sig = JSON.stringify([session,visible.map(q=>q.id)]);
      if (sig===signature) return false;
      signature = sig;
      items = visible;
      panel.querySelector('.cq-notice').textContent = '';
      bar.hidden = more.hidden = !items.length;
      count.textContent = more.textContent = '답할 질문 '+items.length;
      summary.textContent = items[0]?.title || '';
      unmark();
      render();
      changed();
      return true;
    }
    function select(name) {
      if (lastChooser) sent.delete(key(lastChooser));
      terminalLines = [];
      lastChooser = '';
      session = name || '';
      selections.clear();
      show([]);
    }
    return {bar, panel, more, select, show, mark, has:()=>!!items.length};
  }
  window.ctbChoices = {attach};
})();
