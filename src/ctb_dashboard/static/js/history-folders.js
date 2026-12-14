/* 로컬 수정 2026-12-11: 홈(보드) 아래 '프로젝트 폴더'.
 * 위에는 지금 돌아가는 탭 카드(원래 보드), 그 밑에 프로젝트별 폴더.
 * 폴더를 누르면 그 섹션의 지난 대화(최근 순)가 펼쳐지고, 대화를 누르면
 * /api/history/open 이 tmux 세션으로 이어 열어 콘솔로 들어간다(이미 떠 있으면 그 세션으로).
 * 자료: GET /api/history  (~/.local/bin/ctbproj json) */
(function () {
  'use strict';
  function api(path) { return (window.CTB_API_BASE || '') + path; }
  var GROUPS = [
    ['DEV','개발'], ['DOC','문서'], ['DATA','데이터'], ['ENV','작업 환경'], ['ETC','기타']
  ];
  var openKey = null, data = null, busy = false;
  var MUTED = 'color:#8b85a0;';
  var TILE = 'background:rgba(127,127,127,0.10);border:1px solid rgba(127,127,127,0.22);';

  function el(tag, style, text) {
    var e = document.createElement(tag);
    if (style) e.style.cssText = style;
    if (text != null) e.textContent = text;
    return e;
  }

  function root() {
    var r = document.getElementById('history-folders');
    if (r) return r;
    var grid = document.getElementById('grid');
    if (!grid) return null;
    r = el('section', 'padding:4px 20px 28px;');
    r.id = 'history-folders';
    grid.parentNode.insertBefore(r, grid.nextSibling);
    return r;
  }

  function shortName(s) { return s.name.indexOf(' · ') >= 0 ? s.name.split(' · ').slice(1).join(' · ') : s.name; }

  function render() {
    var r = root(); if (!r || !data) return;
    r.textContent = '';
    r.hidden = !data.sections.some(s => s.open > 0);
    if (r.hidden) return;
    var head = el('div', 'display:flex;align-items:baseline;gap:4px 10px;flex-wrap:wrap;margin:6px 0 10px;');
    head.appendChild(el('div', 'font-size:15px;font-weight:700;', '📁 프로젝트'));
    head.appendChild(el('div', 'font-size:12px;' + MUTED,
      '폴더를 누르면 지난 대화가 펼쳐집니다 · 대화를 누르면 이어서 열립니다 (▶ = 지금 탭으로 떠 있음)'));
    r.appendChild(head);
    GROUPS.forEach(function (g) {
      var secs = data.sections.filter(function (s) { return s.key.split('.')[0] === g[0] && s.open > 0; });
      if (!secs.length) return;
      var box = el('div', 'margin:0 0 14px;');
      box.appendChild(el('div', 'font-size:12px;font-weight:600;margin:0 0 6px;' + MUTED, g[1]));
      var row = el('div', 'display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:8px;');
      var listHost = null;
      secs.forEach(function (s) {
        var on = openKey === s.key;
        var t = el('button', 'text-align:left;padding:10px 12px;border-radius:12px;cursor:pointer;color:inherit;' + TILE +
          (on ? 'outline:2px solid rgba(167,139,250,0.8);' : ''));
        t.type = 'button';
        t.appendChild(el('div', 'font-size:13px;font-weight:600;', (on ? '📂 ' : '📁 ') + shortName(s)));
        t.appendChild(el('div', 'font-size:11px;margin-top:3px;' + MUTED,
          s.open + '개 대화' + (s.running ? ' · ▶ ' + s.running + '개 열림' : '') + ' · ' + s.last.slice(5)));
        t.addEventListener('click', function () { openKey = on ? null : s.key; render(); });
        row.appendChild(t);
        if (on) listHost = s;
      });
      box.appendChild(row);
      if (listHost) box.appendChild(list(listHost));
      r.appendChild(box);
    });
  }

  function list(s) {
    var wrap = el('div', 'margin-top:8px;border-radius:12px;padding:6px;' + TILE);
    s.items.forEach(function (it) {
      var b = el('button', 'display:flex;width:100%;gap:10px;align-items:baseline;text-align:left;padding:7px 8px;' +
        'border-radius:8px;cursor:pointer;color:inherit;background:transparent;border:0;');
      b.type = 'button';
      b.addEventListener('mouseenter', function () { b.style.background = 'rgba(127,127,127,0.14)'; });
      b.addEventListener('mouseleave', function () { b.style.background = 'transparent'; });
      b.appendChild(el('span', 'font-size:11px;flex-shrink:0;width:42px;' + MUTED, it.date.slice(5)));
      b.appendChild(el('span', 'font-size:11px;flex-shrink:0;width:44px;' + MUTED, it.agent === 'codex' ? 'Codex' : 'Claude'));
      b.appendChild(el('span', 'font-size:13px;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;', it.title));
      b.appendChild(el('span', 'font-size:11px;flex-shrink:0;' + (it.running ? 'color:#34d399;' : MUTED),
        it.running ? '▶ 열림' : it.n + '말'));
      b.title = it.running ? '지금 열린 탭으로 가기: ' + it.running : '이어서 열기 (' + it.start + ' 시작)';
      b.addEventListener('click', function () { openItem(it, b); });
      wrap.appendChild(b);
    });
    return wrap;
  }

  function openItem(it, b) {
    var con = window.ctbConsole;
    if (it.running) { if (con) con.open(it.running); return; }
    if (busy) return;
    busy = true; b.style.opacity = '0.5';
    window.ctbControl.send('/api/history/open', { method: 'POST', body: JSON.stringify({ id: it.id }) })
      .then(function (res) { return res.json().catch(function () { return {}; }).then(function (j) { return { ok: res.ok, j: j, st: res.status }; }); })
      .then(function (r) {
        busy = false; b.style.opacity = '1';
        if (!r.ok || !r.j.session) { window.alert('열기 실패 (' + r.st + '): ' + (r.j.detail || '')); return; }
        it.running = r.j.session;
        /* 새 세션이 보드 목록에 올라올 틈을 조금 준다 */
        setTimeout(function () { if (con) con.open(r.j.session); load(); }, 1500);
      })
      .catch(function (e) { busy = false; b.style.opacity = '1'; window.alert('요청 실패: ' + e); });
  }

  /* 로컬 수정 2026-12-14: 지금 떠 있는 탭(세션 이름) → 폴더. 보드 OTHERS 를 이 폴더로 묶는다.
   * 한 세션이 여러 섹션에 걸리면 가장 최근 대화가 든 섹션으로. */
  function publishFolders() {
    var map = {}, best = {}, order = 0;
    GROUPS.forEach(function (g) {
      data.sections.forEach(function (s) {
        if (s.key.split('.')[0] !== g[0]) return;
        order += 1;
        var label = shortName(s);
        s.items.forEach(function (it) {
          if (!it.running) return;
          var when = it.date || '';
          if (best[it.running] != null && best[it.running] >= when) return;
          best[it.running] = when;
          map[it.running] = { key: s.key, label: label, order: order };
        });
      });
    });
    var before = JSON.stringify(window.ctbSessionFolder || null);
    window.ctbSessionFolder = map;
    if (JSON.stringify(map) !== before) document.dispatchEvent(new CustomEvent('ctb-folders'));
  }

  function load() {
    fetch(api('/api/history'), { headers: { 'Accept': 'application/json' } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) { if (j && j.sections) {
        for (const s of j.sections) {
          const prefix = s.key.split('.')[0];
          if (!GROUPS.some(g => g[0] === prefix)) GROUPS.push([prefix,prefix]);
        }
        data = j;
        publishFolders();
        render();
      } })
      .catch(function () {});
  }

  /* 12-14: 탭을 닫으면 서버가 분류를 새로 하므로(약 2초) 조금 뒤 다시 읽는다 */
  window.ctbHistoryReload = function () { setTimeout(load, 300); };
  window.ctbFolderLabel = function (key) {
    if (!data || !key) return null;
    for (var i = 0; i < data.sections.length; i++) if (data.sections[i].key === key) return shortName(data.sections[i]);
    return null;
  };
  function start() { load(); setInterval(load, 60000); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
