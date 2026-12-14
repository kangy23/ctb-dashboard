/* Session results stay next to the existing terminal. No generated data in storage. */
(function () {
  'use strict';
  var labels = {image:'이미지', table:'표', pdf:'PDF', visual:'시각화'};
  var svgs = {
    split:'M3 4h18v16H3zM13 4v16', left:'m15 5-7 7 7 7', right:'m9 5 7 7-7 7',
    down:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5', close:'m6 6 12 12M6 18 18 6',
    expand:'M4 10V4h6m4 0h6v6M4 14v6h6m10-6v6h-6', shrink:'M10 4v6H4m16 0h-6V4M4 14h6v6m4 0v-6h6',
    end:'m6 5 7 7-7 7M18 5v14', refresh:'M20 5v6h-6m6 0a8 8 0 1 0-2 7'
  };
  function icon(k) {
    var node = document.createElementNS('http://www.w3.org/2000/svg','svg');
    node.setAttribute('viewBox','0 0 24 24');
    node.setAttribute('aria-hidden','true');
    var path = document.createElementNS(node.namespaceURI,'path');
    path.setAttribute('d',svgs[k]);
    node.appendChild(path);
    return node;
  }
  function make(tag, cls, parent, value) {
    var el = document.createElement(tag);
    if (cls) el.className = 'rf-' + cls;
    if (value != null) el.textContent = value;
    if (parent) parent.appendChild(el);
    return el;
  }
  function label(el, v) { el.title=v; el.setAttribute('aria-label',v); }
  function btn(parent, cls, desc, fn, symbol, text) {
    var el=make('button',cls,parent);
    el.type='button';
    label(el,desc);
    if (symbol) el.appendChild(icon(symbol));
    if (text) make('span',null,el,text);
    el.addEventListener('click',fn);
    return el;
  }
  function option(menu, key, value) {
    var opt=make('option',null,menu,value);
    opt.value=key;
  }
  function load(key) {
    try { return JSON.parse(localStorage.getItem('ctb.results.'+key)); } catch (_) {return null;}
  }
  function save(key, value) {
    try { localStorage.setItem('ctb.results.'+key,JSON.stringify(value)); } catch (_) {}
  }
  function timeLabel(ms) {
    if (!ms) return '';
    var d=new Date(ms);
    return (d.getMonth()+1)+'/'+d.getDate()+' '+('0'+d.getHours()).slice(-2)+':'+('0'+d.getMinutes()).slice(-2);
  }
  function attach(root,terminal,rail,resize,reading) {
    var host=make('div','layout',root);
    terminal.classList.add('rf-terminal');
    host.appendChild(terminal);
    var split=make('div','split',host);
    split.tabIndex=0;
    split.setAttribute('role','separator');
    label(split,'결과 창 크기 조절 · 두 번 누르면 초기화');
    split.setAttribute('aria-valuemin','28');
    split.setAttribute('aria-valuemax','70');
    var panel=make('aside','panel',host);
    panel.id='ctb-results';
    panel.setAttribute('aria-label','이 세션의 결과');
    var toggle=btn(rail,'toggle','결과 창 열기',toggleOpen,'split','결과');
    toggle.setAttribute('aria-controls',panel.id);
    var badge=make('span','badge',toggle);
    var top=make('div','top',panel);
    var row=make('div','bar',top);
    var type=make('span','kind',row);
    var title=make('div','title',row,'결과');
    title.setAttribute('aria-live','polite');
    var download=btn(row,'download','원본 저장',downloadItem,'down');
    var big=btn(row,'expand','크게 보기',zoomPanel,'expand');
    var close=btn(row,'close','결과 창 접기',toggleOpen,'close');
    var actions=make('div','actions',top);
    var filter=make('select','filter',actions);
    label(filter,'결과 종류');
    var jump=make('select','jump',actions);
    label(jump,'결과 목록');
    var autoLabel=make('label','auto',actions);
    var auto=make('input',null,autoLabel);
    auto.type='checkbox';
    label(auto,'새 결과가 나올 때 결과 창 자동 표시');
    make('span',null,autoLabel,'자동 표시');
    var stage=make('div','stage',panel);
    var foot=make('div','foot',panel);
    var prev=btn(foot,'prev','이전 결과',function(){ step(-1); },'left','이전');
    var position=make('span','index',foot);
    var next=btn(foot,'next','다음 결과',function(){ step(1); },null,'다음');
    next.appendChild(icon('right'));
    var latest=btn(foot,'latest','가장 최근 결과 보기',goLatest,'end','최신');
    var note=make('span','note',foot);
    var session=null, rev='', items=[], view=[], current=null, following=true, pages=1, page=1;
    var blocked=false, rejected='', hiddenFor='', first=true, active=false, expanded=false;
    var timer=0, generation=0, drawId=0, objectURL='', activeLoad=null, listLoad=null;
    var media=window.matchMedia('(max-width:800px)');
    var frac=load('width')||45, drag=null, resizeTimer;
    var savedPage=1;
    function width(value) {
      frac=Math.min(70,Math.max(28,Number(value)||45));
      host.style.setProperty('--rf-fraction',frac+'%');
      split.setAttribute('aria-valuenow',String(Math.round(frac)));
      split.setAttribute('aria-orientation',media.matches?'horizontal':'vertical');
    }
    width(frac);
    function refit() {
      clearTimeout(resizeTimer);
      resizeTimer=setTimeout(resize,100);
    }
    function endDrag(e) {
      if (drag==null || e.pointerId!==drag) return;
      drag=null;
      host.classList.remove('rf-drag');
      save('width',frac);
      refit();
    }
    split.addEventListener('pointerdown',function(e) {
      if (e.button!==0) return;
      e.preventDefault();
      drag=e.pointerId;
      split.setPointerCapture(drag);
      host.classList.add('rf-drag');
    });
    split.addEventListener('pointermove',function(e) {
      if (e.pointerId!==drag) return;
      var r=host.getBoundingClientRect();
      width(100*(media.matches?(r.bottom-e.clientY)/r.height:(r.right-e.clientX)/r.width));
    });
    ['pointerup','lostpointercapture','pointercancel'].forEach(function(event){
      split.addEventListener(event,endDrag);
    });
    split.addEventListener('dblclick',function(){ width(45); save('width',frac); refit(); });
    split.addEventListener('keydown',function(e){
      if (!/^Arrow(Left|Right|Up|Down)$/.test(e.key)) return;
      e.stopPropagation(); e.preventDefault();
      width(frac+(/Left|Up/.test(e.key)?3:-3)); save('width',frac); refit();
    });
    if (media.addEventListener) media.addEventListener('change',function(){ width(frac); refit(); });
    function storeState() {
      if (session) save('tab.'+session, {selected: current && current.id, kind: filter.value,
        follow:following, page:page, hiddenFor:hiddenFor, visible:active});
    }
    function zoomPanel() {
      expanded=!expanded;
      host.classList.toggle('rf-large',expanded);
      label(big,expanded?'분할 화면으로':'크게 보기');
      big.replaceChildren(icon(expanded?'shrink':'expand'));
      refit();
    }
    function visible(show) {
      if (!show && expanded) zoomPanel();
      active=show;
      panel.hidden=split.hidden=!show;
      host.classList.toggle('rf-open',show);
      toggle.setAttribute('aria-expanded',String(show));
      label(toggle, show?'결과 창 접기':'이 세션의 이미지와 표 열기');
      if (!show) { cancelPreview(); stage.replaceChildren(); }
      if (reading) reading.artifact(show && current ? current.turn : null);
      refit();
    }
    function token(quiet) {return window.ctbControl.token({silent:quiet});}
    function toggleOpen() {
      if (!session) return;
      if (active) {
        hiddenFor=items.length ? items[items.length-1].id : 'empty';
        visible(false); storeState(); toggle.focus({preventScroll:true}); return;
      }
      if (blocked || !token(true)) {
        if (blocked && token(true)===rejected) window.ctbControl.clear();
        if (!token(false)) return;
        blocked=false;
      }
      hiddenFor='';
      visible(true);
      paint();
      storeState();
      refresh();
    }
    function chosen() { return current ? view.findIndex(function(x){return x.id===current.id;}) : -1; }
    function nav() {
      var i=chosen();
      prev.disabled=i<=0;
      next.disabled=i<0 || i>=view.length-1;
      position.textContent=(i+1)+' / '+view.length;
      jump.value=current?current.id:'';
      var untouched=current && items.length && current.id===items[items.length-1].id &&
        (filter.value==='all' || !filter.value);
      latest.disabled=untouched || !items.length;
      latest.classList.toggle('rf-updated',!untouched && !!items.length);
      latest.querySelector('span').textContent='최신';
      if (current) {
        var j=items.findIndex(function(x){return x.id===current.id;});
        var newer=j<0 ? 0 : items.length-j-1;
        latest.querySelector('span').textContent=newer ? '최신 +'+newer : '최신';
      }
      badge.textContent=items.length ? String(items.length) : '';
      toggle.classList.toggle('rf-present',!!items.length);
    }
    function step(n) {
      var i=chosen()+n;
      if (view[i]) choose(view[i]);
    }
    function choose(item, preserve) {
      current=item;
      following=!!item && item.id===view[view.length-1].id;
      page=preserve?savedPage:1;
      nav();
      paint();
      storeState();
    }
    function goLatest() {
      filter.value='all';
      makeList();
      choose(view[view.length-1]);
    }
    function makeList() {
      var was=filter.value || 'all';
      filter.replaceChildren();
      option(filter,'all','전체 '+items.length);
      Object.keys(labels).forEach(function(k){
        var count=items.filter(function(x){return x.kind===k;}).length;
        if (count) option(filter,k,labels[k]+' '+count);
      });
      filter.value=was;
      if (!filter.value) filter.value='all';
      view=items.filter(function(x){return filter.value==='all' || x.kind===filter.value;});
      jump.replaceChildren();
      view.forEach(function(x,i){ option(jump,x.id,(i+1)+'.  '+x.title+'  ·  '+timeLabel(x.time)); });
      jump.disabled=!view.length;
    }
    filter.addEventListener('change',function(){makeList();choose(view[view.length-1]);});
    jump.addEventListener('change',function(){choose(view.find(function(x){return x.id===jump.value;}));});
    auto.addEventListener('change',function(){
      save('auto',auto.checked);
      if (auto.checked) goLatest();
      storeState();
    });
    panel.addEventListener('keydown',function(e){
      if (e.isComposing || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey) return;
      if (e.key==='Escape') {
        e.stopPropagation(); e.preventDefault();
        if (expanded) zoomPanel(); else toggleOpen();
      } else if (e.target.matches('input,select,textarea,[contenteditable]')) {
        e.stopPropagation();
      } else if (e.key==='ArrowLeft' || e.key==='ArrowRight') {
        if (e.target.closest('.rf-table-scroll')) return;
        e.stopPropagation(); e.preventDefault(); step(e.key==='ArrowLeft'?-1:1);
      }
    });
    function api(name, suffix) {
      return window.ctbControl.api('/api/sessions/'+encodeURIComponent(name)+'/results'+suffix);
    }
    function request(url, task, wait) {
      var timeout=setTimeout(function(){task.abort();},wait);
      return fetch(url,{headers:{'X-CTB-Secret':token(true)},cache:'no-store',signal:task.signal})
        .then(function(res){
          if (res.ok) return res;
          return res.json().catch(function(){return {};}).then(function(data){
            var err=new Error(data.detail || '결과를 불러오지 못했습니다.');
            err.status=res.status;
            throw err;
          });
        }).finally(function(){clearTimeout(timeout);});
    }
    var removeImageControls=null;
    function cancelPreview() {
      drawId++;
      if (removeImageControls) {removeImageControls();removeImageControls=null;}
      if (activeLoad) activeLoad.abort();
      activeLoad=null;
      if (objectURL) URL.revokeObjectURL(objectURL);
      objectURL='';
    }
    function hint(text, again) {
      stage.replaceChildren();
      var empty=make('div','empty',stage);
      make('p',null,empty,text);
      if (again) btn(empty,'retry','다시 시도',again,'refresh','다시 시도');
    }
    function drawTable(data) {
      var wrap=make('div','grid',stage);
      if (!data.rows || !data.rows.length) {hint('표에 표시할 행이 없습니다.');return;}
      var tools=make('div','tools',wrap);
      var search=make('input','search',tools);
      search.type='search'; search.placeholder='표에서 검색'; label(search,'표에서 검색');
      var size=make('div','size',tools);
      var scroll=make('div','table-scroll',wrap);
      scroll.tabIndex=0;
      var table=make('table',null,scroll);
      var h=make('tr',null,make('thead',null,table));
      data.rows[0].forEach(function(v){
        var cell=make('th',null,h,v); cell.scope='col'; cell.title=v;
      });
      var body=make('tbody',null,table);
      var values=data.rows.slice(1);
      var folded=values.map(function(r){return r.join(' ').toLocaleLowerCase();});
      var matched=[],shown=0;
      function more() {
        var frag=document.createDocumentFragment();
        var end=Math.min(shown+80,matched.length);
        for (;shown<end;shown++) {
          var r=make('tr',null,frag);
          values[matched[shown]].forEach(function(v){
            var cell=make('td',null,r,v);
            if (/^[+−-]?\d[\d.,]*(?:[eE][+-]?\d+)?%?p?$/.test(v)) cell.className='rf-number';
            if (v.length>24) cell.title=v;
          });
        }
        body.appendChild(frag);
      }
      function renderRows() {
        var q=search.value.trim().toLocaleLowerCase();
        matched=[];shown=0;
        folded.forEach(function(v,i){ if (!q || v.includes(q)) matched.push(i); });
        size.textContent=(data.sheet?data.sheet+' · ':'')+(q?matched.length+'/':'')+values.length+'행'
          +' × '+data.rows[0].length+'열'+(data.limited?' · 일부 표시':'');
        body.replaceChildren(); scroll.scrollTop=0;
        more();
        if (!matched.length) {
          var empty=make('td','no-match',make('tr',null,body),q?'검색 결과가 없습니다.':'데이터가 없습니다.');
          empty.colSpan=Math.max(data.rows[0].length,1);
        }
      }
      scroll.addEventListener('scroll',function(){
        if (shown<matched.length && scroll.scrollTop+scroll.clientHeight>scroll.scrollHeight-240) more();
      });
      search.addEventListener('input',renderRows);
      renderRows();
    }
    // Keep coordinates in CSS pixels. This lets a split resize retain the
    // same image point at the centre, and a wheel/pinch use its own anchor.
    function imageControls(port,img,tools) {
      const group=make('div','zoom-group',tools);
      group.setAttribute('role','group');
      group.setAttribute('aria-label','이미지 배율');
      const smaller=btn(group,'zoom-out','축소',()=>by(1/1.25),null,'−');
      const value=make('output','zoom-value',group,'…');
      value.setAttribute('aria-label','현재 배율');
      const larger=btn(group,'zoom-in','확대',()=>by(1.25),null,'+');
      const fitButton=btn(group,'fit','화면에 맞춤',fit,null,'맞춤');
      const actual=btn(group,'zoom','원본 크기로 보기',()=>zoom(1),null,'1:1');
      const buttons=[smaller,larger,fitButton,actual];
      buttons.forEach(el=>el.disabled=true);
      port.tabIndex=0;
      port.setAttribute('role','group');
      label(port,'이미지 보기 · 휠로 확대·축소 · 드래그로 이동 · 0으로 맞춤');
      let w=0,h=0,x=0,y=0,scale=1,fitted=true,loaded=false;
      const points=new Map();
      const contain=()=>Math.min(Math.max(1,w-16)/img.naturalWidth,Math.max(1,h-16)/img.naturalHeight);
      const limit=s=>Math.max(Math.min(.10,contain()/4),Math.min(Math.max(8,contain()*4),s));
      function clamp(pos,size,space) {
        return size<=space ? (space-size)/2 : Math.min(0,Math.max(space-size,pos));
      }
      function draw() {
        const iw=img.naturalWidth*scale,ih=img.naturalHeight*scale;
        x=clamp(x,iw,w); y=clamp(y,ih,h);
        img.style.transform='translate3d('+x+'px,'+y+'px,0) scale('+scale+')';
        port.classList.toggle('rf-pannable',iw>w+.01 || ih>h+.01);
        port.classList.toggle('rf-full',!fitted);
        const pct=scale*100;
        value.textContent=(pct<10?pct.toFixed(1):Math.round(pct))+'%';
        smaller.disabled=limit(scale/1.25)>=scale;
        larger.disabled=limit(scale*1.25)<=scale;
        fitButton.setAttribute('aria-pressed',String(fitted));
        actual.setAttribute('aria-pressed',String(!fitted && Math.abs(scale-1)<1e-6));
      }
      function fit() {
        if (!loaded || !w || !h) return;
        fitted=true; scale=contain(); draw();
      }
      function zoom(next, a=w/2, b=h/2, dx=0, dy=0) {
        if (!loaded || !w || !h) return;
        const size=limit(next);
        fitted=false;
        x=a+dx-(a-x)*size/scale; y=b+dy-(b-y)*size/scale;
        scale=size;
        draw();
      }
      function by(factor) { zoom(scale*factor); }
      function reflow() {
        if (!loaded || !port.clientWidth || !port.clientHeight) return;
        const prevW=w,prevH=h;
        w=port.clientWidth; h=port.clientHeight;
        if (fitted) fit();
        else {
          x+=(w-prevW)/2; y+=(h-prevH)/2;
          draw();
        }
      }
      const observer=new ResizeObserver(reflow);
      observer.observe(port);
      img.addEventListener('load',()=>{
        if (!stage.contains(img) || !img.naturalWidth || !img.naturalHeight) return;
        loaded=true;
        buttons.forEach(el=>el.disabled=false);
        reflow();
        img.style.visibility='visible';
      });
      const local=e=>{
        const box=port.getBoundingClientRect();
        return {x:e.clientX-box.left,y:e.clientY-box.top};
      };
      port.addEventListener('wheel',e=>{
        if (!loaded || !e.deltaY || e.altKey || e.metaKey) return;
        e.preventDefault();
        const at=local(e);
        const delta=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?h:1);
        zoom(scale*Math.exp(Math.max(-.35,Math.min(.35,-delta*(e.ctrlKey ? .008 : .002)))),at.x,at.y);
      },{passive:false});
      port.addEventListener('keydown',e=>{
        if (!loaded || e.isComposing || e.altKey || e.metaKey || e.ctrlKey) return;
        const moves={ArrowLeft:[48,0],ArrowRight:[-48,0],ArrowUp:[0,48],ArrowDown:[0,-48]};
        if (e.key==='+' || e.key==='=') by(1.25);
        else if (e.key==='-') by(1/1.25);
        else if (e.key==='0') fit();
        else if (e.key==='1') zoom(1);
        else if (moves[e.key] && port.classList.contains('rf-pannable')) {
          x+=moves[e.key][0]; y+=moves[e.key][1]; draw();
        } else return;
        e.stopPropagation(); e.preventDefault();
      });
      let start=null, moved=false;
      function gesture() {
        const [a,b]=points.values();
        if (!b) return a;
        return {x:(a.x+b.x)/2,y:(a.y+b.y)/2,d:Math.max(1,Math.hypot(b.x-a.x,b.y-a.y))};
      }
      // Consuming the touch sequence here keeps a drag from starting a
      // native fling which would eat the next tap on a nearby zoom button.
      port.addEventListener('touchstart',e=>e.preventDefault(),{passive:false});
      port.addEventListener('pointerdown',e=>{
        if (!loaded || e.button!==0 || points.size>=2) return;
        e.preventDefault();
        port.focus({preventScroll:true});
        port.setPointerCapture(e.pointerId);
        points.set(e.pointerId,local(e));
        start=gesture(); moved=points.size>1;
        port.classList.add('rf-grabbing');
      });
      port.addEventListener('pointermove',e=>{
        if (!points.has(e.pointerId)) return;
        points.set(e.pointerId,local(e));
        const pos=gesture();
        const dx=pos.x-start.x,dy=pos.y-start.y;
        if (!moved && Math.hypot(dx,dy)<4) return;
        moved=true;
        if (points.size===2) zoom(scale*pos.d/start.d,start.x,start.y,dx,dy);
        else if (port.classList.contains('rf-pannable')) {x+=dx; y+=dy; draw();}
        start=pos;
      });
      function up(e) {
        if (!points.delete(e.pointerId)) return;
        if (points.size) {start=gesture(); moved=true;return;}
        port.classList.remove('rf-grabbing');
        if (!moved && e.type==='pointerup' && e.pointerType==='mouse') {
          const pos=local(e);
          if (Math.hypot(pos.x-start.x,pos.y-start.y)>=4) return;
          if (fitted) zoom(scale<.99?1:scale*2,pos.x,pos.y); else fit();
        }
        start=null;
      }
      for (const event of ['pointerup','pointercancel','lostpointercapture']) port.addEventListener(event,up);
      return ()=>{observer.disconnect();points.clear();};
    }
    function drawImage(blob, item) {
      var wrap=make('div','picture',stage);
      var port=make('div','port',wrap);
      var img=make('img',null,port);
      img.alt=item.title; img.draggable=false;
      var tools=make('div','tools',wrap);
      removeImageControls=imageControls(port,img,tools);
      if (item.kind==='pdf') {
        var pnav=make('div','pages',tools);
        var back=btn(pnav,'page-prev','이전 페이지',function(){if (page>1) {page--;paint();storeState();}},'left');
        back.disabled=page<=1;
        make('span',null,pnav,page+' / '+pages+'쪽');
        var forward=btn(pnav,'page-next','다음 페이지',function(){if (page<pages) {page++;paint();storeState();}},'right');
        forward.disabled=page>=pages;
      } else {
        var dim=make('span','dim',tools);
        img.addEventListener('load',function(){dim.textContent=img.naturalWidth+' × '+img.naturalHeight;});
      }
      img.addEventListener('error',function(){if (stage.contains(img)) {cancelPreview();hint('이 그림을 표시할 수 없습니다.',paint);}});
      objectURL=URL.createObjectURL(blob);
      img.src=objectURL;
    }
    function paint() {
      cancelPreview();
      if (!active) return;
      nav();
      var item=current;
      if (reading) reading.artifact(item && item.turn);
      download.hidden=!item || (item.kind==='table' && item.origin==='inline') || item.kind==='visual';
      type.textContent=item?labels[item.kind]:'';
      title.textContent=item?item.title:'결과';
      title.title=item?item.title+' · '+timeLabel(item.time):'';
      note.textContent=item?timeLabel(item.time):'';
      if (!item) {
        hint('이 탭에 이미지나 표가 생기면 여기에 표시됩니다.');
        return;
      }
      if (item.kind==='visual') {
        stage.replaceChildren();
        var frame=make('iframe','visual',stage);
        frame.setAttribute('sandbox','allow-scripts');
        frame.setAttribute('title',item.title);
        frame.src=window.ctbControl.api('/api/sessions/'+encodeURIComponent(session)+'/visualizations/'+encodeURIComponent(item.visual_id));
        return;
      }
      var stamp=drawId;
      var task=new AbortController();
      activeLoad=task;
      hint('불러오는 중…');
      request(api(session,'/'+item.id+'?page='+page),task,16000).then(function(r){
        if (stamp!==drawId) return;
        pages=Number(r.headers.get('X-Result-Pages')||1);
        return item.kind==='table'?r.json():r.blob();
      }).then(function(data){
        if (stamp!==drawId || !data) return;
        stage.replaceChildren();
        if (item.kind==='table') drawTable(data);
        else drawImage(data,item);
      }).catch(function(err){
        if (stamp!==drawId) return;
        if (page>1 && err.status===404) { page=1; paint(); return; }
        hint(err.name==='AbortError'?'미리보기 응답이 늦어지고 있습니다.':err.message,paint);
      });
    }
    function downloadItem() {
      if (!current) return;
      var at=generation, item=current;
      request(api(session,'/'+item.id+'?download=true'),new AbortController(),18000)
        .then(function(res){return res.blob();}).then(function(blob){
          if (at!==generation || !current || current.id!==item.id) return;
          var link=make('a',null,document.body);
          link.href=URL.createObjectURL(blob);
          link.download=item.origin==='file'?item.title:'대화-이미지-'+item.id.slice(0,6)+'.'+(blob.type.split('/')[1]||'png');
          link.click();link.remove();
          setTimeout(function(){ URL.revokeObjectURL(link.href); },30000);
        }).catch(function(){
          if (at===generation) note.textContent='저장 실패';
        });
    }
    function update(data) {
      if (!data || !Array.isArray(data.items) || (!first && rev===data.revision)) return;
      var old=current && current.id;
      var pref=first ? (load('tab.'+session)||{}) : {};
      rev=data.revision; items=data.items;
      if (reading) reading.update(session, data.turns || []);
      if (first) {
        old=pref.selected;
        hiddenFor=pref.hiddenFor||'';
        savedPage=Math.max(1,Number(pref.page)||1);
        following=pref.follow!==false;
        makeList();
        if (pref.kind) filter.value=pref.kind;
      }
      makeList();
      var newest=items.length && items[items.length-1].id;
      if (newest && auto.checked && !active && hiddenFor && newest!==hiddenFor) {
        filter.value='all';
        makeList();
        following=true;
      }
      var stay=view.find(function(x){return x.id===old;});
      if (following && (auto.checked || !stay)) current=view[view.length-1] || null;
      else current=stay || view[view.length-1] || null;
      if (current && current.id!==old) page=1;
      else if (first) page=savedPage;
      var wasOpen=active;
      if (!active && ((first && pref.visible) || (newest && auto.checked && newest!==hiddenFor))) {
        visible(true);hiddenFor='';
      }
      nav();
      if (active && (!wasOpen || first || !current || current.id!==old)) paint();
      else if (active && current) note.textContent=timeLabel(current.time);
      if (items.length) storeState();
      first=false;
    }
    function refresh() {
      clearTimeout(timer);
      if (!session || document.hidden || listLoad) return;
      if (blocked && token(true)!==rejected) blocked=false;
      if (!token(true) || blocked) {
        if (reading) reading.unavailable(session, 403);
        badge.textContent=''; label(toggle,'결과 보기 · 대시보드 제어 토큰 필요');
        if (active) {
          visible(false);
          if (blocked) badge.textContent='!';
        }
        timer=setTimeout(refresh,3000);return;
      }
      var id=generation;
      var task=new AbortController();
      listLoad=task;
      var retry=2300;
      request(api(session,'?since='+encodeURIComponent(rev)+(reading?'&reading=true':'')),task,8500).then(function(res){
        if (res.status===204) {
          if (generation===id && current && note.textContent==='재연결 중') note.textContent=timeLabel(current.time);
          return null;
        }
        return res.json();
      }).then(function(data){
        if (generation!==id) return;
        if (data) update(data);
      }).catch(function(err){
        if (generation!==id) return;
        retry=5000;
        if (reading) reading.unavailable(session, err.status);
        if (err.status===403) {
          blocked=true; rejected=token(true);
          visible(false); badge.textContent='!';
          label(toggle,'결과 보기 · 토큰 다시 확인');
        } else if (active && !current) {
          hint(err.status===404?'이 탭의 대화 기록을 기다리는 중입니다.':'연결을 확인하는 중입니다.',refresh);
        } else if (active) note.textContent='재연결 중';
      }).finally(function(){
        if (generation===id) {listLoad=null;timer=setTimeout(refresh,retry);}
      });
    }
    function select(name) {
      if (name && !/^(?:codex(?:[_-]|$)|claude)/.test(name)) name=null;
      if (name && session===name) {refresh();return;}
      if (session && !first) storeState();
      generation++;
      clearTimeout(timer);
      if (listLoad) listLoad.abort();
      listLoad=null; session=name; rev=''; first=true; items=[];view=[]; current=null;
      following=true; blocked=false; rejected=''; page=1; pages=1; hiddenFor='';
      auto.checked=load('auto')!==false;
      filter.replaceChildren();jump.replaceChildren();title.textContent='결과';type.textContent='';
      toggle.hidden=!name;
      visible(false);nav();
      if (session) refresh();
    }
    document.addEventListener('visibilitychange',function(){
      clearTimeout(timer);
      if (!document.hidden) refresh();
    });
    visible(false);
    return {select:select};
  }
  window.ctbResultFeed={attach:attach};
})();
