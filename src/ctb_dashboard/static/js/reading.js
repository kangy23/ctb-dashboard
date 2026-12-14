/* The request strip and answer reader share the result feed's authenticated
 * snapshot. They never post console keys, alter its textarea or store messages. */
(function () {
  'use strict';
  const compact = s => String(s || '').replace(/\s+/g, ' ').trim();
  const plain = s => String(s || '').normalize('NFC').toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');
  const stamp = ms => {
    if (!ms) return '';
    const d = new Date(ms);
    return (d.getMonth()+1)+'/'+d.getDate()+' '+String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0');
  };
  const at = (arr, n) => arr[Math.max(0, Math.min(arr.length-1, n))];
  const last = a => a[a.length-1];
  function add(parent, tag, cls, text) {
    const e = document.createElement(tag);
    e.className = cls;
    if (text != null) e.textContent = text;
    if (tag === 'button') e.type = 'button';
    parent.appendChild(e);
    return e;
  }
  function requests(turns) {
    const rows = [];
    for (const turn of turns) {
      for (const req of turn.requests) rows.push({ ...req, turn, number: rows.length + 1 });
    }
    return rows;
  }

  function terminalPrompt(lines, start) {
    const parts = [lines[start].slice(1).trim()];
    for (let i = start + 1; i < lines.length && /^\s{2,}\S/.test(lines[i]); ++i) {
      parts.push(lines[i].slice(2).trimEnd());
    }
    return parts.join('\n');
  }

  // A terminal alone cannot tell us that a task was fulfilled. Use explicit
  // final messages when available. A last plain Claude reply above its
  // completion footer is a fallback for sessions with no transcript hook.
  function terminalReply(lines, start, end, codex, state) {
    if (codex || state !== 'idle') return '';
    let from = -1;
    for (let i = start + 1; i < end; ++i) {
      const s = lines[i];
      if (/^[●⏺]\s+/.test(s)) {
        from = /^[●⏺]\s+(?:\w+\(|Read |Wrote |Searched |Ran |Updated |User answered|Task |Bash |Web Search)/.test(s) ? -1 : i;
      } else if (/^\s*[⎿└]/.test(s)) {
        from = -1;
      } else if (/^[✻✽✢✶✳✦]\s+\S/.test(s) && from >= 0) {
        return lines.slice(from, i).map((line, n) => n ? line.replace(/^  /,'') : line.slice(1).trim()).join('\n').trim();
      }
    }
    return '';
  }

  // When the transcript is missing, only consider measurements in the
  // output under the last live request. Do not parse a user's example.
  function screenProgress(lines, start, end) {
    let from = start + 1;
    while (from < end && /^\s{2,}\S/.test(lines[from])) ++from;
    for (let i=end-1; i>=Math.max(from,end-150); --i) {
      if (!lines[i] || lines[i].length>200) continue;
      const m = lines[i].match(/^[ \t.•●⏺│└⎿]*(?:진행(?:률)?|progress)\s*(?:\[([^\]\r\n]{1,42})\])?\s*[:：]\s*(\d{1,10})\s*(?:(%)|\/\s*(\d{1,10}))\s*$/i);
      if (!m) continue;
      const done=Number(m[2]), total=m[3]?100:Number(m[4]);
      if (total>0 && done<=total) return {
        done, total, stage:'화면의 진행 단계', percent:Math.floor(100*done/total), ratio:!m[3]
      };
    }
  }

  function samePrompt(a, b) {
    if (compact(a) === compact(b)) return true;
    const x = plain(a), y = plain(b);
    return Math.min(x.length, y.length) >= 6 && (x.startsWith(y) || y.startsWith(x));
  }

  // Match from the end, so two copies of "계속" land on different turns.
  // During rapid polling a request may already be on screen while its
  // transcript event is still in transit.
  function correlate(lines, indices, codex, turns, state) {
    const rows = requests(turns), anchors = [];
    const fallback = [];
    let cursor = rows.length - 1;
    for (let n = indices.length-1; n >= 0; --n) {
      const line = indices[n], end = indices[n+1] ?? lines.length;
      const text = terminalPrompt(lines, line);
      if (!text || /^\[(?:Pasted text|붙여넣은 텍스트)/i.test(text)) continue;
      let j = cursor;
      while (j >= 0 && !samePrompt(text, rows[j].text)) --j;
      let row;
      if (j >= 0) {
        row = rows[j];
        cursor = j-1;
      } else if (!turns.length) {
        const answer = terminalReply(lines, line, end, codex, state);
        const id = 'pane-' + n + '-' + text.slice(0,32);
        const turn = {id, answer, state:answer ? 'answered' : n===indices.length-1 ? 'open' : 'unknown',
          requests:[{id, text, time:0}], fallback:true};
        row = {id, text, turn, time:0};
        if (turn.state==='open' && state==='working') row.progress=screenProgress(lines,line,end);
        fallback.unshift(row);
      }
      if (row) anchors.unshift({line, end, row});
    }
    if (!rows.length) {
      fallback.forEach((r,i) => { r.number = i+1; });
      rows.push(...fallback);
    }
    return {rows, anchors};
  }

  // Identify the final prose even when the terminal wraps Korean text,
  // removes markdown punctuation or starts halfway through a long answer.
  function markFinal(lines, nodes, from, until, raw, usage) {
    if (!raw || from >= until) return;
    const text = plain(raw);
    if (!text) return;
    let start = -1, finish = -1, pos = 0;
    for (let i = from; i < until; ++i) {
      const s = lines[i];
      if (/^[❯›✻✽✢✶✳✦]|^─{10,}$/.test(s)) {
        if (start >= 0) break;
        continue;
      }
      const part = plain(s);
      if (!part) continue;
      if (start < 0) {
        const offset = text.indexOf(part.slice(0,22));
        const lead = /^[●⏺•]\s/.test(s);
        if (offset < 0 || (!lead && part.length < 7) || (offset && from > 0)) continue;
        if (part.length < 7 && !text.startsWith(part)) continue;
        start = i;
        pos = offset;
      }
      const next = text.indexOf(part.slice(0,12), pos);
      if (next >= pos && next-pos < 500) {
        finish = i;
        pos = next + Math.min(part.length, 12);
      }
    }
    if (finish < 0 || !nodes[start] || !nodes[finish]) return;
    for (let i=start; i<=finish; ++i) {
      if (nodes[i]) nodes[i].dataset.reading = 'answer';
    }
    nodes[start].classList.add('cr-first');
    nodes[finish].classList.add('cr-last');
    if (usage) nodes[finish].dataset.ctbUsage = usageSummary(usage);
  }

  const number = v => Number(v).toLocaleString('ko-KR', {maximumFractionDigits:2});
  function windowLabel(minutes) {
    if (minutes===10080) return '주간';
    if (minutes%1440===0) return (minutes/1440)+'일';
    if (minutes%60===0) return (minutes/60)+'시간';
    return minutes+'분';
  }
  function usageSummary(u) {
    const parts = [];
    if (Number.isFinite(u.total)) parts.push('이번 실행 '+number(u.total)+' 토큰');
    const limits = u.limits || [];
    parts.push(limits.length ? '계정 잔여 '+limits.map(w=>windowLabel(w.minutes)+' '+number(w.remaining)+'%').join(' · ') : '계정 잔여 정보 없음');
    return parts.join('  ·  ');
  }
  function addUsage(parent, usage, requests) {
    if (!usage) return;
    const details = add(parent,'details','cr-usage');
    add(details,'summary','',usageSummary(usage));
    const breakdown = [];
    if (Number.isFinite(usage.input)) breakdown.push('입력 '+number(usage.input));
    if (Number.isFinite(usage.output)) breakdown.push('출력 '+number(usage.output));
    if (breakdown.length) add(details,'p','',usage.provider+' · '+breakdown.join(' · ')+' 토큰');
    const included = [];
    if (usage.cache_read) included.push('캐시 읽기 '+number(usage.cache_read));
    if (usage.cache_write) included.push('캐시 쓰기 '+number(usage.cache_write));
    if (usage.reasoning) included.push('추론 '+number(usage.reasoning));
    if (included.length) add(details,'p','',included.join(' · ')+' 토큰은 합계에 포함됩니다.');
    if (requests>1) add(details,'p','',requests+'개 요청을 함께 처리한 실행의 합계입니다.');
    if (usage.limits?.length) {
      const measured = usage.as_of ? stamp(usage.as_of)+' 기준' : '응답 당시 기준';
      add(details,'p','',measured+'으로 기록한 계정 잔여량입니다.');
      for (const w of usage.limits) if (w.reset) {
        add(details,'p','',windowLabel(w.minutes)+' 한도 갱신 시각 · '+stamp(w.reset*1000));
      }
    } else add(details,'p','','이 실행에는 계정 한도 기록이 없습니다.');
  }

  function attach(opts) {
    const template = document.getElementById('ctb-reading-ui');
    if (!template) return null;
    const {root, header, before, tail, wrap, status} = opts;
    const fragment = template.content.cloneNode(true);
    const dock = fragment.querySelector('.cr-dock'), toggle = fragment.querySelector('.cr-toggle');
    const side = fragment.querySelector('#cr-side'), reader = fragment.querySelector('#cr-answer');
    const q = selector => dock.querySelector(selector) || side.querySelector(selector) || reader.querySelector(selector);
    const request = q('.cr-request'), history = q('.cr-history'), ask = q('.cr-ask');
    const prompt = q('#cr-prompt'), page = q('.cr-page'), article = q('article');
    const list = q('.cr-list'), chat = q('.cr-chat'), selectBox = q('#cr-select');
    const input = q('.cr-form textarea'), send = q('.cr-form button'), error = q('.cr-error');
    const mobile = window.matchMedia('(max-width: 720px)');
    const threads = new Map();
    const prefs = new Map();
    const serviceButtons = Array.from(side.querySelectorAll('[data-cr-provider]'));
    const modelMenus = Array.from(side.querySelectorAll('[data-cr-model]'));
    const share = q('.cr-share input');
    function preference() {
      if (!prefs.has(session)) {
        const pref={provider:'auto',auto:'auto',claude:'haiku',codex:'codex'};
        try {
          const saved = JSON.parse(localStorage.getItem('ctb.questions.models.'+session)||'null');
          if (['auto','claude','codex'].includes(saved?.provider)) pref.provider=saved.provider;
          for (const menu of modelMenus) {
            const key=menu.dataset.crModel;
            if (Array.from(menu.options).some(o=>o.value===saved?.[key])) pref[key]=saved[key];
          }
        } catch (_) {}
        prefs.set(session,pref);
      }
      return prefs.get(session);
    }
    function savePreference() {
      try { localStorage.setItem('ctb.questions.models.'+session,JSON.stringify(preference())); } catch (_) {}
    }
    function paintModels() {
      const pref = preference(), provider = pref.provider;
      const name = provider==='auto' ? '선택될 AI' : provider === 'codex' ? 'Codex' : 'Claude';
      q('.cr-auto').hidden=provider!=='auto';
      for (const b of serviceButtons) {
        b.setAttribute('aria-pressed', String(b.dataset.crProvider===provider));
        b.disabled = !!active?.pending;
      }
      for (const menu of modelMenus) {
        menu.hidden = menu.dataset.crModel!==provider;
        menu.value = pref[menu.dataset.crModel];
        menu.disabled = !!active?.pending;
      }
      const length = Math.min(6,active?.history.length || 0);
      q('.cr-share').hidden = !length;
      const crosses = provider==='auto' || active?.history.slice(-6).some(h=>h.provider!==provider);
      share.checked = !!length && (active.share[provider] ?? !crosses);
      share.disabled = !!active?.pending;
      q('.cr-share span').textContent = '이전 문답 '+length+'개도 '+name+'에 보내기';
      q('.cr-notice').textContent = provider==='auto' ?
        '잔여량에 맞춰 Claude 또는 Codex의 상위 모델에 선택한 자료와 질문을 보냅니다. 한도·접근 문제 시 다른 모델을 시도합니다.' :
        '선택한 자료와 질문을 '+name+'에 보냅니다. 원래 탭의 모델은 유지됩니다.';
    }
    for (const b of serviceButtons) b.addEventListener('click',()=>{
      if (active?.pending) return;
      preference().provider=b.dataset.crProvider;
      if (active) active.error='';
      savePreference(); paintModels(); controls();
    });
    for (const menu of modelMenus) menu.addEventListener('change',()=>{
      if (active?.pending) return;
      preference()[menu.dataset.crModel]=menu.value;
      if (active) active.error='';
      savePreference(); paintModels(); controls();
    });
    share.addEventListener('change',()=>{
      if (active) active.share[preference().provider]=share.checked;
    });
    let session = null, turns = [], lines = [], indices = [], codex = false, unavailable = 0;
    let rows = [], anchors = [], finals = [], state = '', current = null, artifact = null;
    let mode = '', only = false, awaiting = '', chosen = '', picked = '', expanded = false, frame = 0;
    let filter = 'all', ascending = false, snippet = '', active = null, returnFocus = null, displayed = null;
    const inbox = window.ctbChoices?.attach({
      side, tail, post:opts.postChoice,
      changed:() => {
        if (mode==='questions') q('.cq-more').hidden = true;
        opts.resize();
      },
      open:toggle => {
        if (mode==='questions' && !toggle) return;
        openSide('questions');
      }
    });
    wrap.appendChild(reader);
    status.classList.add('cr-status');
    dock.appendChild(status);
    function positionToggle() {
      if (mobile.matches) dock.insertBefore(toggle, status);
      else header.insertBefore(toggle, before);
    }
    positionToggle();
    mobile.addEventListener('change', () => { positionToggle(); opts.resize(); });
    function currentState() {
      const item = (window.ctbSessionAll || []).find(it => it.name === session);
      return item?.state || '';
    }
    function statusOf(row) {
      if (row.turn.answer) return 'answered';
      if (row.turn.state !== 'open' || row.turn !== last(rows)?.turn) return 'check';
      return state === 'working' ? 'running' : 'check';
    }
    function badge(row) {
      const group = statusOf(row);
      if (group === 'answered') return '답변 있음';
      if (group === 'running') return '진행 중';
      if (row.turn.state === 'stopped') return '중단됨';
      if (row.turn.state === 'open' && state === 'waiting') return '입력 대기';
      return '확인 필요';
    }
    function collapse() {
      expanded = false;
      prompt.hidden = true;
      request.setAttribute('aria-expanded','false');
    }
    function expand() {
      if (!current) return;
      prompt.hidden = false;
      expanded = true;
      request.setAttribute('aria-expanded','true');
      q('.cr-text').scrollTop = 0;
    }
    function displayRow(row) {
      if (current?.id !== row?.id) collapse();
      current = row || null;
      request.hidden = !current;
      const text = row?.text || '';
      const summary = compact(text);
      if (request.querySelector('span').textContent !== summary) request.querySelector('span').textContent = summary;
      const body = q('.cr-text');
      if (body.textContent !== text) body.textContent = text;
      q('#cr-prompt span').textContent = row ? ['#'+row.number, stamp(row.time), badge(row)].filter(Boolean).join(' · ') : '';
      request.title = '요청 전문 ' + (expanded ? '접기' : '펼치기');
      history.querySelector('b').textContent = String(rows.length);
      history.title = '이 세션의 요청 '+rows.length+'개 보기';
      if (mode === 'list') {
        for (const btn of q('.cr-rows').querySelectorAll('button[data-id]')) {
          btn.setAttribute('aria-current',String(btn.dataset.id === row?.id));
        }
      }
    }
    function forTurn(id) {
      const related = rows.filter(r => r.turn.id === id);
      return related.find(r => r.id === picked) || last(related);
    }
    function follow() {
      frame = 0;
      if (!session) return;
      if (only && chosen) return displayRow(forTurn(chosen));
      if (artifact && forTurn(artifact)) return displayRow(forTurn(artifact));
      const selected = rows.find(r => r.id === picked);
      if (selected) return displayRow(selected);
      let row = last(rows);
      if (anchors.length && tail.clientHeight && !opts.atEnd()) {
        const cut = tail.getBoundingClientRect().top + tail.clientHeight * .48;
        let lo = 0, hi = anchors.length;
        while (lo < hi) {
          const mid = (lo+hi)>>1;
          const node = tail.children[anchors[mid].line];
          if (node && node.getBoundingClientRect().top <= cut) lo = mid+1;
          else hi = mid;
        }
        row = lo ? anchors[lo-1].row : rows[anchors[0].row.number-2] || anchors[0].row;
      }
      displayRow(row);
    }
    function schedule() { if (!frame) frame = requestAnimationFrame(follow); }
    function sync() {
      if (!session) return;
      const linked = correlate(lines, indices, codex, turns, state);
      rows = linked.rows;
      anchors = linked.anchors;
      const all = turns.length ? turns : rows.map(r => r.turn);
      finals = all.filter(t => !!t.answer);
      const nodes = tail.children;
      for (const el of tail.querySelectorAll('[data-reading]')) {
        delete el.dataset.reading;
        delete el.dataset.ctbUsage;
        el.classList.remove('cr-first','cr-last');
      }
      for (const item of anchors) {
        if (nodes[item.line]) nodes[item.line].dataset.reading = 'request';
        if (item.row.id === last(item.row.turn.requests).id)
          markFinal(lines, nodes, item.line+1, item.end, item.row.turn.answer, item.row.turn.usage);
      }
      const preceding = anchors.length ? rows[anchors[0].row.number-2] : last(rows);
      if (preceding) markFinal(lines, nodes, 0, anchors[0]?.line ?? lines.length, preceding.turn.answer, preceding.turn.usage);
      if (only && awaiting) {
        const arrived = finals.find(t => t.id === awaiting);
        if (arrived) { chosen = arrived.id; awaiting = ''; }
      }
      if (only) paintAnswer();
      if (mode === 'list') paintList();
      if (mode === 'chat') { follow(); paintChoices(); }
      schedule();
    }
    function render(nextLines, nextIndices, isCodex, chooser) {
      if (!session) return;
      lines = nextLines;
      indices = nextIndices;
      codex = isCodex;
      if (!isCodex && session.startsWith('claude')) inbox?.show(chooser ? [chooser] : []);
      inbox?.mark(lines);
      sync();
    }

    function paintAnswer() {
      const selected = finals.find(t => t.id === chosen) || last(finals);
      chosen = selected?.id || '';
      const index = finals.indexOf(selected);
      q('.cr-index').textContent = selected ? (index+1)+' / '+finals.length : '';
      q('.cr-prev').disabled = index <= 0;
      q('.cr-next').disabled = q('.cr-latest').disabled = index < 0 || index === finals.length-1;
      const info = q('.cr-info');
      let notice = '';
      if (state === 'waiting') notice = '입력을 기다리고 있어요. 전체 보기에서 확인하세요.';
      else if (last(rows)?.turn.state === 'open' && state === 'working')
        notice = selected ? '새 요청을 처리 중이에요. 이전 답변을 보고 있습니다.' : '작업 중입니다. 최종 답변이 오면 여기에 표시됩니다.';
      if (unavailable && selected) notice = '연결을 확인하고 있어요. 마지막으로 받은 답변을 표시합니다.';
      info.textContent = notice;
      info.hidden = !notice;
      if (!selected) {
        displayed = null;
        article.className = 'cr-empty';
        article.textContent = unavailable === 403 ? '결과를 보려면 대시보드 제어 토큰이 필요합니다.' :
          unavailable ? '이 탭의 대화 기록을 확인할 수 없어요. 전체 보기에서 출력을 확인하세요.' :
          '아직 최종 답변이 없습니다.';
        return;
      }
      if (displayed?.id === chosen && displayed.answer === selected.answer) {
        if (JSON.stringify(displayed.usage)!==JSON.stringify(selected.usage)) {
          const old = article.querySelector('.cr-usage');
          const wasOpen = old?.open;
          old?.remove();
          addUsage(article,selected.usage,selected.requests.length);
          const fresh = article.querySelector('.cr-usage');
          if (fresh && wasOpen) fresh.open=true;
          displayed=selected;
        }
        return;
      }
      displayed = selected;
      article.className = '';
      article.replaceChildren();
      // HTML comes exclusively from the dashboard's markdown allowlist.
      // Keep all terminal fallbacks, user text and side-chat content literal.
      if (selected.html && !selected.fallback) {
        article.innerHTML = selected.html;
        for (const link of article.querySelectorAll('a')) {
          link.target = '_blank';
          link.rel = 'noopener noreferrer';
        }
        for (const table of article.querySelectorAll('table')) {
          const holder = document.createElement('div');
          holder.className = 'cr-table';
          table.before(holder);
          holder.appendChild(table);
        }
      } else {
        add(article, 'div', 'cr-literal', selected.answer);
      }
      addUsage(article,selected.usage,selected.requests.length);
      page.scrollTop = 0;
    }
    function onlyAnswers(on, id) {
      only = !!on;
      awaiting = on && current?.turn.state === 'open' && !id ? current.turn.id : '';
      if (on) {
        opts.beforeOnly();
        chosen = id || (current?.turn.answer ? current.turn.id : '');
      }
      reader.hidden = !only;
      wrap.classList.toggle('cr-only', only);
      toggle.setAttribute('aria-pressed',String(only));
      toggle.querySelector('span').textContent = only ? '전체 보기' : '결과만';
      toggle.title = only ? '중간 작업과 최종 답변 함께 보기' : '중간 작업을 숨기고 최종 답변만 읽기';
      collapse();
      if (on) paintAnswer();
      else picked = '';
      schedule();
    }
    function step(n) {
      if (!only) return false;
      const i = finals.findIndex(turn => turn.id === chosen);
      const turn = at(finals, i+n);
      if (turn) { awaiting = ''; picked = ''; chosen = turn.id; paintAnswer(); follow(); }
      return true;
    }
    function paintProgress(button, row) {
      const answered=statusOf(row)==='answered';
      const stat=row.progress;
      const amount=answered ? 100 : stat?.percent;
      if (!answered && !stat && statusOf(row)!=='running') return;
      const block=add(button,'span','cr-progress');
      const text=answered ? '답변 도착' : stat ? stat.stage+(stat.ratio?' '+stat.done+'/'+stat.total:'') : '진행률 집계 중';
      add(block,'span','',!answered && amount===100 ? text+' · 단계 완료' : text);
      const bar=add(block,'progress','');
      bar.max=100;
      bar.setAttribute('aria-label',text);
      if (Number.isFinite(amount)) {
        bar.value=amount;
        add(block,'b','',amount+'%');
        if (!answered && amount===100) block.title='해당 단계가 끝났습니다. 최종 답변을 기다리고 있습니다.';
      } else {
        block.title='전체 작업량이 확인되면 진행률이 표시됩니다.';
      }
    }
    function paintList() {
      const counts = {all: rows.length, running:0, answered:0, check:0};
      for (const row of rows) counts[statusOf(row)]++;
      const overview = q('.cr-overview');
      overview.hidden=!counts.all;
      if (counts.all) {
        const pct=Math.floor(100*counts.answered/counts.all);
        overview.querySelector('strong').textContent=pct+'%';
        overview.querySelector('span').textContent='답변 도착 '+counts.answered+' / '+counts.all;
        overview.querySelector('progress').max=counts.all;
        overview.querySelector('progress').value=counts.answered;
      }
      const filters = q('.cr-filters');
      const labels = {all:'전체', running:'진행 중', answered:'답변 있음', check:'확인 필요'};
      for (const [key, label] of Object.entries(labels)) {
        let b = filters.querySelector('[data-filter="'+key+'"]');
        if (!b) {
          b = add(filters,'button','','');
          b.dataset.filter = key;
          b.addEventListener('click', () => { filter = key; paintList(); q('.cr-rows').scrollTop = 0; });
        }
        b.textContent = label+' '+counts[key];
        b.setAttribute('aria-pressed',String(filter === key));
      }
      q('.cr-order span').textContent = turns.length ? (rows.length>=120 ? '최근 요청 120개' : '보낸 요청 '+rows.length+'개') : '현재 불러온 화면 기준';
      q('.cr-order button').textContent = ascending ? '오래된순 ↑' : '최신순 ↓';
      const box = q('.cr-rows');
      const shown = rows.filter(row => filter === 'all' || filter === statusOf(row));
      if (!ascending) shown.reverse();
      const signature = [session, ascending, filter, unavailable, state, opts.canGrow(), ...shown.map(r => r.id+' '+r.turn.state+' '+r.text+' '+JSON.stringify(r.progress))].join('\n');
      if (box._signature === signature) return;
      box._signature = signature;
      const top = box.scrollTop;
      box.replaceChildren();
      for (const row of shown) {
        const button = add(box,'button','cr-entry');
        button.dataset.id = row.id;
        button.setAttribute('aria-current', String(current?.id === row.id));
        const meta = add(button,'span','cr-meta');
        add(meta,'span','', ['#'+row.number, stamp(row.time)].filter(Boolean).join(' · '));
        add(meta,'b','cr-'+statusOf(row), badge(row));
        add(button,'span','cr-snippet',compact(row.text));
        paintProgress(button,row);
        button.addEventListener('click', () => {
          artifact = null;
          picked = row.id;
          closeSide(false);
          if (row.turn.answer) onlyAnswers(true, row.turn.id);
          else if (only) { onlyAnswers(false); picked = row.id; }
          displayRow(row);
          expand();
          request.focus({preventScroll:true});
        });
      }
      if (!shown.length) add(box,'div','cr-empty',!rows.length ? '표시할 요청이 아직 없습니다.' : labels[filter]+' 항목이 없습니다.');
      if (!turns.length && opts.canGrow()) {
        const earlier = add(box,'button','cr-earlier','이전 기록 더 불러오기');
        earlier.addEventListener('click',opts.loadEarlier);
      }
      box.scrollTop = top;
    }
    function sizeSide() {
      const vv = window.visualViewport;
      side.style.top = (vv?.offsetTop || 0)+'px';
      const height = vv?.height || window.innerHeight;
      side.style.height = height+'px';
      side.classList.toggle('cr-short', height < 500);
    }
    function closeSide(restore=true) {
      if (!mode) return;
      mode = '';
      active = null;
      snippet = '';
      side.hidden = true;
      side.remove();
      root.classList.remove('cr-aside');
      history.setAttribute('aria-expanded','false');
      ask.setAttribute('aria-expanded','false');
      inbox?.bar.setAttribute('aria-expanded','false');
      opts.resize();
      if (restore && returnFocus?.isConnected) returnFocus.focus({preventScroll:true});
    }
    function openSide(which) {
      if (!session) return;
      if (mode === which) { closeSide(); return; }
      opts.disarm();
      collapse();
      returnFocus = which === 'list' ? history : which === 'questions' ? inbox.bar : ask;
      mode = which;
      root.appendChild(side);
      root.classList.add('cr-aside');
      list.hidden = which !== 'list';
      chat.hidden = which !== 'chat';
      const choosing = which === 'questions';
      if (inbox) {
        inbox.panel.hidden = !choosing;
        inbox.more.hidden = choosing || !inbox.has();
        inbox.bar.setAttribute('aria-expanded',String(choosing));
      }
      side.hidden = false;
      history.setAttribute('aria-expanded',String(!list.hidden));
      ask.setAttribute('aria-expanded',String(!chat.hidden));
      q('#cr-heading').textContent = choosing ? '답할 질문' : list.hidden ? '결과 질문' : '요청 목록';
      q('.cr-mode').textContent = !chat.hidden ? '요청 목록' : '결과 질문';
      sizeSide();
      opts.resize();
      active = null;
      if (!list.hidden) { snippet = ''; paintList(); }
      else if (!chat.hidden) paintChoices();
      const focus = choosing ? (q('.cq-option[aria-pressed=true]') || q('.cq-option') || q('.cq-restore') || q('.cr-close')) :
        !chat.hidden && active ? input : q('.cr-close');
      focus.focus({preventScroll:true});
    }

    function controls() {
      const problem = active?.error || '';
      error.hidden = !problem;
      error.textContent = problem;
      input.disabled = !active;
      input.placeholder = active && !active.answer ? '진행 중인 요청에 대해 질문하세요' : '이 결과에 관해 질문하세요';
      send.disabled = !active || !!active.pending || !input.value.trim() || input.value.length > input.maxLength;
      send.textContent = active?.pending ? '답변 중…' : '질문 보내기';
      ask.classList.toggle('cr-unread', Array.from(threads.values()).some(t => t.session === session && t.unread));
    }
    // Selection is optional. It can only originate in this tab's terminal
    // output or the visible answer. It never includes a work input field.
    const excerpt = q('.cr-excerpt');
    function selectedText() {
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed || sel.rangeCount !== 1) return '';
      const range = sel.getRangeAt(0);
      const source = only ? article : tail;
      if (!source.contains(range.commonAncestorContainer)) return '';
      if (source === tail) {
        for (const node of tail.querySelectorAll('[data-hidden-inputbox],[data-pending-text]')) {
          if (range.intersectsNode(node)) return '';
        }
      }
      return sel.toString().trim().slice(0, 8000);
    }
    function paintExcerpt() {
      excerpt.hidden = !active || (!active.excerpt && !snippet);
      excerpt.textContent = active?.excerpt ? '선택한 부분 빼기' : '선택한 '+snippet.length+'자 함께 보내기';
      excerpt.setAttribute('aria-pressed', String(!!active?.excerpt));
      excerpt.disabled = !!active?.pending;
      q('.cr-source div').textContent = !active ? '' : '내 요청\n'+active.prompt+
        (active.answer ? '\n\n최종 답변\n'+active.answer : '\n\n아직 최종 답변이 없습니다.')+
        (active.excerpt ? '\n\n선택한 부분\n'+active.excerpt : '');
    }
    root.addEventListener('pointerdown', e => {
      if (e.target.closest('.cr-ask, .cr-chip-ask, .cr-mode')) snippet = selectedText();
    }, true);
    document.addEventListener('selectionchange', () => {
      if (mode !== 'chat' || !active) return;
      const text = selectedText();
      if (text) { snippet = text; paintExcerpt(); }
    });
    excerpt.addEventListener('click', () => {
      if (!active || active.pending) return;
      active.excerpt = active.excerpt ? '' : snippet;
      q('.cr-source').open = !!active.excerpt;
      q('.cr-chat-scroll').scrollTop = 0;
      paintExcerpt();
    });
    function paintChat() {
      paintModels();
      const log = q('.cr-messages');
      log.replaceChildren();
      input.value = active?.draft || '';
      q('.cr-source').hidden = !active;
      paintExcerpt();
      const intro = q('.cr-intro');
      intro.hidden = false;
      if (!active) {
        intro.textContent = '이 탭에서 보낸 요청이 확인되면 여기서 질문할 수 있습니다.';
        if (unavailable) intro.textContent = unavailable===403 ?
          '대시보드 제어 토큰이 필요합니다. 결과 창에서 토큰을 확인해 주세요.' :
          '아직 질문할 요청이 보이지 않아요. 요청 목록에서 이전 기록을 불러와 보세요.';
        q('.cr-source div').textContent = '';
      } else {
        active.unread = false;
        intro.textContent = active.answer
          ? '결과에서 궁금한 점을 물어보세요. 예를 들어 “두 번째 결론은 어떤 근거로 나온 거야?”처럼 질문할 수 있어요.'
          : '아직 최종 답변이 없어도 요청에 대해 질문할 수 있어요. 중간 결과가 필요하면 화면에서 원하는 부분을 선택하고 함께 보내기를 누르세요.';
        for (const h of active.history) {
          add(log,'div','cr-question',h.question);
          add(log,'span','cr-by',h.label);
          add(log,'div','cr-reply',h.answer);
        }
        if (active.pending) {
          add(log,'div','cr-question',active.pending);
          add(log,'div','cr-wait',active.pendingLabel+'에서 답변을 작성하고 있어요…');
        }
        intro.hidden = !!log.childElementCount;
      }
      controls();
      const scroll = q('.cr-chat-scroll');
      scroll.scrollTop = scroll.scrollHeight;
    }
    function chooseQuestion(id) {
      const row = rows.find(r => r.id === id);
      let next = null, received = false;
      if (row) {
        const key = JSON.stringify([session, id, row.turn.id]);
        next = threads.get(key);
        const clip = (s, max) => s.length <= max ? s : s.slice(0,max-34)+'\n… (긴 내용의 뒷부분은 생략됨)';
        if (!next || next.fullPrompt !== row.text || (next.original && next.original !== row.turn.answer)) {
          next = {session, id, history:[], share:{}, draft:'', error:'', pending:'', excerpt:'', fullPrompt:row.text,
            original:row.turn.answer, prompt:clip(row.text,8000), answer:clip(row.turn.answer,40000)};
          threads.set(key, next);
        } else if (!next.original && row.turn.answer) {
          next.original = row.turn.answer;
          next.answer = clip(row.turn.answer,40000);
          received = true;
        }
      }
      if (active !== next || !next || received) {
        active = next;
        q('.cr-source').open = false;
        paintChat();
      }
      selectBox.value = next?.id || '';
    }
    function paintChoices() {
      const choices = rows.slice().reverse();
      const use = active?.id || current?.id || choices[0]?.id;
      const sig = [use, ...choices.map(r => r.id + badge(r))].join('|');
      if (selectBox._signature !== sig) {
        selectBox._signature = sig;
        selectBox.replaceChildren();
        if (!use || !choices.some(r => r.id === use)) add(selectBox,'option','','요청을 선택하세요').value = '';
        for (const row of choices) {
          const opt = add(selectBox,'option','','#'+row.number+' · '+badge(row)+' · '+compact(row.text).slice(0,100));
          opt.value = row.id;
        }
        selectBox.disabled = !choices.length;
      }
      chooseQuestion(use);
    }
    async function submit(e) {
      e.preventDefault();
      const t = active, question = input.value.trim();
      if (!t || t.pending || !question || question.length > input.maxLength) return;
      const pref = preference(), provider = pref.provider, model = pref[provider];
      const menu = modelMenus.find(m=>m.dataset.crModel===provider);
      const label = provider==='auto' ? '자동 · 최고 품질' : (provider==='codex' ? 'Codex' : 'Claude')+' · '+menu.selectedOptions[0].textContent;
      const previous = share.checked ? t.history.slice(-6).map(h=>({question:h.question, answer:h.answer})) : [];
      t.draft = '';
      t.error = '';
      t.pending = question;
      t.pendingLabel = label;
      paintChat();
      input.focus({preventScroll:true});
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), provider==='auto'?160000:90000);
      try {
        const res = await window.ctbControl.send('/api/sessions/'+encodeURIComponent(t.session)+'/result-question', {
          method:'POST', signal:controller.signal,
          body:JSON.stringify({question, selected_request:t.prompt, selected_answer:t.answer,
            ...(t.answer ? {} : {context:'request'}), ...(t.excerpt ? {selected_excerpt:t.excerpt} : {}),
            ...(model==='haiku'?{}:{model}), history:previous})
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.answer) {
          throw new Error(typeof data.detail === 'string' ? data.detail : '답변을 받지 못했습니다. 다시 보내 주세요.');
        }
        const by = provider==='auto' && data.label ?
          ['자동',data.label,data.effort,data.reason,data.as_of ? stamp(data.as_of)+' 기준' : ''].filter(Boolean).join(' · ') : label;
        const actual=provider==='auto' && data.provider ? data.provider : provider;
        t.history.push({question, answer:data.answer,provider:actual,label:by});
        // Cross-provider sharing is always explicit, including automatic routing.
        for (const key of ['claude','codex','auto']) if (key!==actual || key==='auto') delete t.share[key];
        t.unread = t !== active || mode !== 'chat';
      } catch (err) {
        t.error = err.name === 'AbortError' ? '응답 시간이 길어졌습니다. 잠시 뒤 다시 보내 주세요.' :
          err instanceof TypeError ? '연결을 확인하고 다시 보내 주세요.' : err.message;
        t.draft = question + (t.draft ? '\n'+t.draft : '');
      } finally {
        clearTimeout(timer);
        t.pending = '';
        if (t === active && mode === 'chat') paintChat();
        else controls();
      }
    }
    function escape() {
      if (expanded) { collapse(); return true; }
      if (mode) { closeSide(); return true; }
      if (only) { onlyAnswers(false); return true; }
      return false;
    }
    function select(name) {
      if (name && name === session) return;
      if (frame) { cancelAnimationFrame(frame); frame = 0; }
      closeSide(false);
      collapse();
      session = name && /^(?:claude|codex(?:[_-]|$))/.test(name) ? name : null;
      state = currentState();
      inbox?.select(session);
      lines = []; indices = []; turns = []; rows = []; anchors = []; finals = [];
      picked = chosen = awaiting = ''; displayed = artifact = null; unavailable = 0;
      filter = 'all';
      reader.hidden = true;
      only = false;
      wrap.classList.remove('cr-only');
      toggle.setAttribute('aria-pressed','false');
      toggle.querySelector('span').textContent = '결과만';
      toggle.title = '중간 작업을 숨기고 최종 답변만 읽기';
      toggle.hidden = history.hidden = ask.hidden = !session;
      article.replaceChildren();
      q('.cr-rows').replaceChildren();
      q('.cr-rows')._signature = null;
      selectBox._signature = null;
      selectBox.replaceChildren();
      q('.cr-messages').replaceChildren();
      q('.cr-source div').textContent = '';
      input.value = '';
      displayRow(null);
      controls();
    }
    function update(name, data) {
      if (!session || name !== session || !Array.isArray(data)) return;
      unavailable = 0;
      turns = data.filter(t => t && Array.isArray(t.requests) && t.requests.length);
      if (session.startsWith('codex') && inbox?.show([...(last(turns)?.questions || [])].sort((a,b)=>(b.time||0)-(a.time||0)))) inbox.mark(lines);
      sync();
    }
    function lost(name, statusCode) {
      if (!session || name !== session) return;
      const code = statusCode || 500;
      if (unavailable === code) return;
      unavailable = code;
      if (code === 403 || code === 404) {
        turns = [];
        artifact = null;
        if (session.startsWith('codex')) inbox?.show([]);
        if (code === 403 && mode !== 'chat') closeSide(false);
      }
      sync();
    }
    function showLog() { if (only) onlyAnswers(false); }
    function artifactSelected(id) {
      if (artifact === id) return;
      artifact = id || null;
      schedule();
    }
    function followScroll() {
      if (only || expanded || mode) return;
      picked = '';
      artifact = null;
      schedule();
    }
    request.addEventListener('click', () => expanded ? collapse() : expand());
    q('#cr-prompt button').addEventListener('click', () => { collapse(); request.focus({preventScroll:true}); });
    document.addEventListener('pointerdown', e => {
      if (expanded && !request.contains(e.target) && !prompt.contains(e.target)) collapse();
    }, true);
    toggle.addEventListener('click',() => onlyAnswers(!only));
    q('.cr-prev').addEventListener('click',() => step(-1));
    q('.cr-next').addEventListener('click',() => step(1));
    q('.cr-latest').addEventListener('click',() => step(finals.length));
    history.addEventListener('click',() => openSide('list'));
    ask.addEventListener('click',() => openSide('chat'));
    q('.cr-close').addEventListener('click',() => closeSide());
    q('.cr-mode').addEventListener('click',() => openSide(mode === 'chat' ? 'list' : 'chat'));
    q('.cr-order button').addEventListener('click',() => {ascending = !ascending; paintList(); q('.cr-rows').scrollTop=0;});
    q('.cr-form').addEventListener('submit', submit);
    selectBox.addEventListener('change', () => { snippet = ''; chooseQuestion(selectBox.value); });
    input.addEventListener('input', () => {
      if (!active) return;
      active.draft = input.value; active.error = ''; controls();
    });
    input.addEventListener('keydown', e => {
      if (e.key === 'Enter' && !e.isComposing && e.keyCode !== 229 && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        if (!e.repeat) submit(e);
      }
    });
    side.addEventListener('keydown', e => {
      e.stopPropagation();
      if (e.key === 'Escape' && !e.isComposing && e.keyCode !== 229) {
        e.preventDefault(); closeSide();
      }
      if (mobile.matches && e.key === 'Tab') {
        const controls = Array.from(side.querySelectorAll('button, textarea, select, summary, [tabindex="0"]'))
          .filter(x => !x.disabled && x.getClientRects().length);
        if (document.activeElement === (e.shiftKey ? controls[0] : last(controls))) {
          e.preventDefault(); (e.shiftKey ? last(controls) : controls[0])?.focus();
        }
      }
    });
    for (const type of ['keyup','keypress']) side.addEventListener(type, e => e.stopPropagation());
    tail.addEventListener('scroll', followScroll, {passive:true});
    window.addEventListener('ctb:sessions', () => {
      if (!session || currentState() === state) return;
      state = currentState();
      sync();
    });
    window.visualViewport?.addEventListener('resize',() => { if (mode) sizeSide(); });
    window.visualViewport?.addEventListener('scroll',() => { if (mode) sizeSide(); });
    window.addEventListener('resize',() => { if (mode) sizeSide(); schedule(); });
    return {dock, questionBar:inbox?.bar, select, render, update, unavailable:lost, artifact:artifactSelected, showLog, escape,
      ask:() => {
        if (mode!=='chat') openSide('chat');
        else (active ? input : q('.cr-close')).focus({preventScroll:true});
      }, previous:() => step(-1), inSide:target => side.contains(target), page:() => only ? page : null};
  }
  window.ctbReading = {attach};
})();
