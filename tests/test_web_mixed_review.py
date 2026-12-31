"""Drop into a FreeHand tests/ directory, then run with --require-browser. Uses synthetic data only."""
import json
import threading

import pytest
import test_web_e2e as e2e
from freehand import control, server, session


@pytest.fixture()
def page(chrome_binary):
    browser = e2e.CDPPage(chrome_binary)
    try:
        yield browser
    finally:
        browser.close()


@pytest.mark.parametrize('search', (False, True), ids=['settled','search'])
@pytest.mark.parametrize('repeat', (False, True), ids=['distinct','identical-text'])
def test_external_history_must_not_repeat_live_answers(tmp_path, isolated_home, page, search, repeat):
    """A local streaming turn between a clean snapshot and a watcher append is already on screen."""
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        session.set_trust(tmp_path, True)
        c = hub.create(tmp_path)
        journal = c.dir / 'log' / 'journal.jsonl'
        journal.parent.mkdir(parents=True, exist_ok=True)
        p = page
        p.navigate(f'{server.address(httpd, hub)}#{c.dir.name}')
        p.wait_for('Boolean(view.state) && view.stream?.readyState===1 && !log.querySelector(".you")')
        tags = [0, 0 if repeat else 1, 2]

        def write(i, *, external=False):
            q = f'Q{i}'
            suffix = f'Marker{tags[i]}End'
            with c.lock:
                with journal.open('a', encoding='utf-8') as f:
                    for j, row in enumerate([dict(kind='user', text=q),
                                             dict(kind='assistant', text='Synthetic reply: ' + suffix),
                                             dict(kind='turn_end', status='replied', summary='')]):
                        f.write(json.dumps(dict(ts=1700000000 + 3*i + j, **row)) + '\n')
                if external:
                    return  # The real journal watcher must detect this write.
                c.mine()
            for event in [dict(type='user', text=q, n=i), dict(type='model_call', turn=i),
                          dict(type='text', delta='Synthetic reply: '), dict(type='text', delta=suffix),
                          dict(type='block_end'), dict(type='turn_end', status='replied', summary='', turn=i),
                          dict(type='idle', state=c.state())]:
                c.emit(event)
            p.wait_for(f"log.querySelectorAll('.you').length==={i+1} && !view.paced.size && !atWork(view.state)"
                       f" && (log.innerText.match(/Marker[0-2]End/g)||[]).length==={i+1}")

        def visible():
            return p.eval("({q:[...log.querySelectorAll('.you')].map(n=>Number(n.dataset.n)),"
                          "a:[...log.innerText.matchAll(/Marker([0-2])End/g)].map(m=>Number(m[1]))})")

        write(0)
        p.wait_for('!liveRefresh && !view.liveDirty')
        if search:
            p.eval("openFind();$('findtext').value='zz_nothing';"
                   "$('findtext').dispatchEvent(new Event('input',{bubbles:true}))")
            p.wait_for("!$('findbar').hidden && $('findtext').value==='zz_nothing'")
        write(1)
        if not search:
            p.wait_for('!liveRefresh && !view.liveDirty')
        assert visible() == {'q': [0, 1], 'a': tags[:2]}
        write(2, external=True)
        p.wait_for("log.innerText.includes('Marker2End') && !view.paced.size", timeout=8)
        before = visible()
        if search:
            p.eval('closeFind()')
        p.wait_for('!liveRefresh && !view.liveDirty')
        after = visible()
        rows = [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]
        assert [r['text'] for r in rows if r['kind']=='assistant'] == [f'Synthetic reply: Marker{i}End' for i in tags]
        expected = {'q':[0,1,2], 'a':tags}
        assert (before, after) == (expected, expected)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_real_search_and_tool_output_survive_repeated_external_turns(tmp_path, isolated_home, page):
    """A real find query stays live while an external writer adds tools and more turns."""
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        session.set_trust(tmp_path, True)
        c = hub.create(tmp_path)
        journal = c.dir / 'log' / 'journal.jsonl'
        journal.parent.mkdir(parents=True, exist_ok=True)
        p = page
        p.navigate(f'{server.address(httpd, hub)}#{c.dir.name}')
        p.wait_for('Boolean(view.state) && view.stream?.readyState===1 && !log.querySelector(".you")')

        def put(rows):
            with c.lock, journal.open('a', encoding='utf-8') as f:
                for i, row in enumerate(rows):
                    f.write(json.dumps(dict(ts=1700000100 + len(rows) * 3 + i, **row)) + '\n')

        # Turn 0 is a normal local live turn, then the watcher has a clean snapshot baseline.
        put([dict(kind='user', text='Q0'), dict(kind='assistant', text='Reply Marker0End'),
             dict(kind='turn_end', status='replied', summary='')])
        c.mine()
        for ev in [dict(type='user', text='Q0', n=0), dict(type='model_call', turn=0),
                   dict(type='text', delta='Reply Marker0End'), dict(type='block_end'),
                   dict(type='turn_end', status='replied', summary='', turn=0), dict(type='idle', state=c.state())]:
            c.emit(ev)
        p.wait_for('!liveRefresh && !view.liveDirty && log.innerText.includes("Marker0End")')

        # Keep a real hit open while the next turn is written locally, then externally.
        p.eval("openFind();$('findtext').value='Marker';"
               "$('findtext').dispatchEvent(new Event('input',{bubbles:true}))")
        p.wait_for("finder.ranges.length === 1")
        put([dict(kind='user', text='Q1'), dict(kind='assistant', text='Reply Marker1End'),
             dict(kind='turn_end', status='replied', summary='')])
        c.mine()
        for ev in [dict(type='user', text='Q1', n=1), dict(type='model_call', turn=1),
                   dict(type='text', delta='Reply Marker1End'), dict(type='block_end'),
                   dict(type='turn_end', status='replied', summary='', turn=1), dict(type='idle', state=c.state())]:
            c.emit(ev)
        p.wait_for("log.innerText.includes('Marker1End') && !view.paced.size && !atWork(view.state)")
        assert p.eval('[finder.ranges.length, view.historyStale, view.liveDirty]') == [1, True, True]

        def external(i, *, tool=False):
            rows = [dict(kind='user', text=f'Q{i}')]
            if tool:
                rows.extend([dict(kind='tool_call', tool='bash',
                                  args=json.dumps({'command': 'echo ToolOnlyNeedle'})),
                             dict(kind='tool_result', tool='bash', exit_code=0)])
            rows.extend([dict(kind='assistant', text=f'Reply Marker{i}End'),
                         dict(kind='turn_end', status='replied', summary='')])
            put(rows)

        external(2, tool=True)
        p.wait_for("log.innerText.includes('Marker2End') && !view.paced.size", timeout=8)
        expected = {'q': [0, 1, 2], 'a': [0, 1, 2]}
        visible = "({q:[...log.querySelectorAll('.you')].map(n=>Number(n.dataset.n)),"
        visible += "a:[...log.innerText.matchAll(/Marker([0-2])End/g)].map(m=>Number(m[1]))})"
        assert p.eval(visible) == expected
        tool_ok = p.eval("log.querySelectorAll('.step').length === 1 && "
                             "log.querySelector('.step .cmd').textContent.includes('ToolOnlyNeedle')")
        assert tool_ok
        assert p.eval('finder.ranges.length') == 3

        # A second external turn arrives while the same live find is still open (the normal append path).
        external(3)
        p.wait_for("log.innerText.includes('Marker3End') && !view.paced.size", timeout=8)
        got = p.eval("({q:[...log.querySelectorAll('.you')].map(n=>Number(n.dataset.n)),"
                         "a:[...log.innerText.matchAll(/Marker([0-3])End/g)].map(m=>Number(m[1]))})")
        assert got == {'q': [0, 1, 2, 3], 'a': [0, 1, 2, 3]}
        assert p.eval('finder.ranges.length') == 4
        p.eval('closeFind()')
        p.wait_for('!liveRefresh && !view.liveDirty')
        got = p.eval("({q:[...log.querySelectorAll('.you')].map(n=>Number(n.dataset.n)),"
                         "a:[...log.innerText.matchAll(/Marker([0-3])End/g)].map(m=>Number(m[1]))})")
        assert got == {'q': [0, 1, 2, 3], 'a': [0, 1, 2, 3]}
        tool_ok = p.eval("log.querySelectorAll('.step').length === 1 && "
                             "log.querySelector('.step .cmd').textContent.includes('ToolOnlyNeedle')")
        assert tool_ok
    finally:
        httpd.shutdown()
        httpd.server_close()

def test_refresh_does_not_mark_an_unseen_assistant_tail_as_rendered(tmp_path, isolated_home, page):
    """A snapshot can grow without changing seq when a foreign writer adds to the journal."""
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    p = page
    try:
        session.set_trust(tmp_path, True)
        c = hub.create(tmp_path)
        p.navigate(f'{server.address(httpd, hub)}#{c.dir.name}')
        p.wait_for('Boolean(view.state) && view.stream?.readyState===1 && !log.querySelector(".you")')
        p.eval(r"""(() => {
          window.__h1 = [{type:'user', text:'u0', queued:false, images:0, at:1700000000, pictures:[], n:0},
            {type:'assistant', text:'A0', at:1700000001, turn:0},
            {type:'turn_end', status:'replied', summary:'', at:1700000002, turn:0}];
          window.__h2 = [...__h1, {type:'assistant', text:'MISSING-A1', at:1700000003, turn:0},
            {type:'turn_end', status:'replied', summary:'', at:1700000004, turn:0}];
          window.__s = (view.appliedSeq || 0) + 10;
          window.__fetchSeq = __s;
          window.__fetchCalls = [];
          window.__origFetch = window.fetch;
          window.fetch = function(url) {
            if (String(url).includes('history=recent&turns=8')) {
              __fetchCalls.push(String(url));
              return Promise.resolve(new Response(JSON.stringify({history: __h2, seq: __fetchSeq,
                state: {...view.state, busy:false, elsewhere:true}, older:null, previews:[]}),
                {status:200, headers:{'Content-Type':'application/json'}}));
            }
            return __origFetch.apply(this, arguments);
          };
          view.appliedSeq = __s;
          drawHistory(__h1, false);
          setState({...view.state, busy:false, elsewhere:true});
        })()""")
        p.eval("show({type:'external', seq:__s, history:__h1, state:{...view.state, busy:false, elsewhere:true}, done:false})")
        p.wait_for('__fetchCalls.length===1 && liveRefresh===null', timeout=10)
        assert p.eval('[view.replayed.length, view.liveDirty, log.innerText.includes("MISSING-A1")]') == [3, True, False]
        # The next real snapshot includes the tail as an append: draw it once, then accept the same snapshot as the baseline.
        p.eval("window.__fetchSeq=__s+1; show({type:'external', seq:__s+1, history:__h2, "
               "state:{...view.state, busy:false, elsewhere:true}, done:false})")
        p.wait_for('view.appliedSeq===__s+1 && !liveRefresh && !view.liveDirty', timeout=10)
        assert p.eval('log.innerText.split("MISSING-A1").length-1') == 1
        assert p.eval('view.replayed.length===5 && __fetchCalls.length===2')
        assert not p.exceptions
    finally:
        p.eval('if (window.__origFetch) window.fetch=window.__origFetch; window.__origFetch=null; true')
        httpd.shutdown()
        httpd.server_close()

def test_refresh_does_not_mark_an_unseen_note_as_rendered(tmp_path, isolated_home, page):
    """The proof must cover non-assistant rows too, not just compare visible replies."""
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    p = page
    try:
        session.set_trust(tmp_path, True)
        c = hub.create(tmp_path)
        p.navigate(f'{server.address(httpd, hub)}#{c.dir.name}')
        p.wait_for('Boolean(view.state) && view.stream?.readyState===1 && !log.querySelector(".you")')
        p.eval(r"""(() => {
          window.__h1 = [{type:'user', text:'u0', queued:false, images:0, at:1700000000, pictures:[], n:0},
            {type:'assistant', text:'A0', at:1700000001, turn:0},
            {type:'turn_end', status:'replied', summary:'', at:1700000002, turn:0}];
          window.__h2 = [...__h1, {type:'shared', text:'Shared with the model: unseen note'}];
          window.__s = (view.appliedSeq || 0) + 10;
          window.__fetchSeq = __s;
          window.__fetchCalls = [];
          window.__origFetch = window.fetch;
          window.fetch = function(url) {
            if (String(url).includes('history=recent&turns=8')) {
              __fetchCalls.push(String(url));
              return Promise.resolve(new Response(JSON.stringify({history: __h2, seq: __fetchSeq,
                state: {...view.state, busy:false, elsewhere:true}, older:null, previews:[]}),
                {status:200, headers:{'Content-Type':'application/json'}}));
            }
            return __origFetch.apply(this, arguments);
          };
          view.appliedSeq = __s;
          drawHistory(__h1, false);
          setState({...view.state, busy:false, elsewhere:true});
        })()""")
        p.eval("show({type:'external', seq:__s, history:__h1, state:{...view.state, busy:false, elsewhere:true}, done:false})")
        p.wait_for('__fetchCalls.length===1 && liveRefresh===null', timeout=10)
        assert p.eval('[view.replayed.length, view.liveDirty, log.innerText.includes("unseen note")]') == [3, True, False]
        p.eval("window.__fetchSeq=__s+1; show({type:'external', seq:__s+1, history:__h2, "
               "state:{...view.state, busy:false, elsewhere:true}, done:false})")
        p.wait_for('view.appliedSeq===__s+1 && !liveRefresh && !view.liveDirty', timeout=10)
        assert p.eval('document.querySelectorAll("#log .note").length') == 1
        assert p.eval('view.replayed.length===4 && __fetchCalls.length===2')
        assert not p.exceptions
    finally:
        p.eval('if (window.__origFetch) window.fetch=window.__origFetch; window.__origFetch=null; true')
        httpd.shutdown()
        httpd.server_close()

def test_live_only_note_does_not_vouch_for_an_unseen_shared_note(tmp_path, isolated_home, page):
    """A snapshot warning can look like a note, but it cannot prove that a new journal note was rendered."""
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    p = page
    try:
        session.set_trust(tmp_path, True)
        c = hub.create(tmp_path)
        p.navigate(f'{server.address(httpd, hub)}#{c.dir.name}')
        p.wait_for('Boolean(view.state) && view.stream?.readyState===1 && !log.querySelector(".you")')
        p.eval(r"""(() => {
          window.__h1 = [{type:'user', text:'u0', queued:false, images:0, at:1700000000, pictures:[], n:0},
            {type:'assistant', text:'A0', at:1700000001, turn:0},
            {type:'turn_end', status:'replied', summary:'', at:1700000002, turn:0}];
          window.__h2 = [...__h1, {type:'shared', text:'Shared with the model: unseen note'}];
          window.__s = (view.appliedSeq || 0) + 10;
          window.__fetchSeq = __s;
          window.__fetchCalls = 0;
          window.__origFetch = window.fetch;
          window.fetch = function(url) {
            if (String(url).includes('history=recent&turns=8')) {
              __fetchCalls++;
              return Promise.resolve(new Response(JSON.stringify({history: __h2, seq: __fetchSeq,
                state: {...view.state, busy:false, elsewhere:true}, older:null, previews:[]}),
                {status:200, headers:{'Content-Type':'application/json'}}));
            }
            return __origFetch.apply(this, arguments);
          };
          view.appliedSeq = __s;
          drawHistory(__h1, false);
          add(el('div', 'note', 'Previous turn was recovered from a snapshot.'));
          view.historyStale = true;  // as the live turn_end that carried snapshot_warning did
          view.liveDirty = true;
          setState({...view.state, busy:false, elsewhere:true});
          maybeRefreshLive();
        })()""")
        p.wait_for('__fetchCalls===1 && liveRefresh===null', timeout=10)
        assert p.eval('[view.replayed.length, view.liveDirty, view.historyStale,'
                      ' log.innerText.includes("unseen note"), log.querySelectorAll(".note").length,'
                      ' log.innerText.includes("recovered from a snapshot")]'
                      ) == [3, True, True, False, 1, True]
        p.eval("window.__fetchSeq=__s+1; show({type:'external', seq:__s+1, history:__h2, "
               "state:{...view.state, busy:false, elsewhere:false}, done:false})")
        p.wait_for('view.appliedSeq===__s+1 && !liveRefresh && !view.liveDirty', timeout=10)
        assert p.eval('document.querySelectorAll("#log .note").length') == 1
        assert p.eval('log.innerText.includes("unseen note")')
        assert p.eval('view.replayed.length===4 && __fetchCalls===2')
        assert not p.exceptions
    finally:
        p.eval('if (window.__origFetch) window.fetch=window.__origFetch; window.__origFetch=null; true')
        httpd.shutdown()
        httpd.server_close()


def test_turns_with_file_changes_still_fold_the_live_window(tmp_path, isolated_home, page):
    """File-change notes are normal history; proving them must not disable trimming for editing turns."""
    history_page = control.HistoryIndex.LIVE_TURNS
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    p = page
    try:
        session.set_trust(tmp_path, True)
        c = hub.create(tmp_path)
        journal = c.dir / 'log' / 'journal.jsonl'
        journal.parent.mkdir(parents=True, exist_ok=True)
        p.navigate(f'{server.address(httpd, hub)}#{c.dir.name}')
        p.wait_for('Boolean(view.state) && view.stream?.readyState===1 && !log.querySelector(".you")')
        for i in range(history_page + 1):
            files = [{'path': f'edited_{i}.py', 'added': 2, 'removed': 1}]
            text = f'Edited reply {i} with **bold**'
            with journal.open('a', encoding='utf-8') as f:
                for j, row in enumerate([dict(kind='user', text=f'Edit request {i}'),
                                         dict(kind='assistant', text=text),
                                         dict(kind='changes', files=files),
                                         dict(kind='turn_end', status='replied', summary='')]):
                    f.write(json.dumps(dict(ts=1700001000.0 + 4 * i + j, **row)) + '\n')
            c.mine()
            for event in [dict(type='user', text=f'Edit request {i}', n=i), dict(type='model_call', turn=i),
                          dict(type='assistant', text=text), dict(type='changes', files=files),
                          dict(type='turn_end', status='replied', summary='', turn=i),
                          dict(type='idle', state=c.state())]:
                c.emit(event)
            shown = min(i + 1, history_page)
            older = str(i >= history_page).lower()
            p.wait_for(f'log.innerText.includes("Edited reply {i} with") && !view.liveDirty'
                       f' && !liveRefresh && log.querySelectorAll(":scope > .you").length==={shown}'
                       f' && Boolean(log.querySelector(".earlier"))==={older}', timeout=10)
        assert p.eval('log.querySelectorAll("[data-history-type=changes]").length') == history_page
        assert p.eval('view.historyStale === false && view.liveCount === 0')
        assert p.eval('view.replayed.length') == history_page * 4
        assert p.eval('!view.sent.includes("Edit request 0") && view.sent.includes("Edit request 8")')
        assert p.eval('Boolean(log.querySelector(".earlier"))')
        assert not p.exceptions
        assert not p.console_errors
    finally:
        httpd.shutdown()
        httpd.server_close()

def test_refresh_does_not_borrow_an_identical_steer_for_an_unseen_turn(tmp_path, isolated_home, page):
    """Two delivered steers can have identical text. A row from turn 0 must not vouch for turn 1's copies."""
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    p = page
    try:
        session.set_trust(tmp_path, True)
        c = hub.create(tmp_path)
        p.navigate(f'{server.address(httpd, hub)}#{c.dir.name}')
        p.wait_for('Boolean(view.state) && view.stream?.readyState===1 && !log.querySelector(".you")')
        p.eval(r"""(() => {
          window.__h1 = [{type:'user', text:'First main', queued:false, images:0, at:1700002000, pictures:[], n:0},
            {type:'user', text:'Same steer', queued:true, images:0, at:1700002001, pictures:[]},
            {type:'assistant', text:'First reply', at:1700002002, turn:0},
            {type:'turn_end', status:'replied', summary:'', at:1700002003, turn:0}];
          window.__h2 = [...__h1,
            {type:'user', text:'Second main', queued:false, images:0, at:1700002010, pictures:[], n:1},
            {type:'user', text:'Same steer', queued:true, images:0, at:1700002011, pictures:[]},
            {type:'user', text:'Same steer', queued:true, images:0, at:1700002012, pictures:[]},
            {type:'assistant', text:'Second reply', at:1700002013, turn:1},
            {type:'turn_end', status:'replied', summary:'', at:1700002014, turn:1}];
          window.__snap = __h1;
          window.__s = (view.appliedSeq || 0) + 10;
          window.__fetchSeq = __s;
          window.__fetchCalls = 0;
          window.__origFetch = window.fetch;
          window.fetch = function(url) {
            if (String(url).includes('history=recent&turns=8')) {
              __fetchCalls++;
              return Promise.resolve(new Response(JSON.stringify({history: __snap, seq: __fetchSeq,
                state: {...view.state, busy:false, elsewhere:true}, older:null, previews:[]}),
                {status:200, headers:{'Content-Type':'application/json'}}));
            }
            return __origFetch.apply(this, arguments);
          };
          view.appliedSeq = __s;
          drawHistory(__h1, false);
          view.historyStale = true;
          view.liveDirty = true;
          setState({...view.state, busy:false, elsewhere:true});
          maybeRefreshLive();
        })()""")
        p.wait_for('__fetchCalls===1 && liveRefresh===null && !view.liveDirty', timeout=10)
        assert p.eval('view.replayed.length === 4 && log.querySelectorAll(":scope > .you.queued").length === 1')
        p.eval("window.__snap=__h2; show({type:'external', seq:__s, history:__h1, "
               "state:{...view.state, busy:false, elsewhere:true}, done:false})")
        p.wait_for('__fetchCalls===2 && liveRefresh===null', timeout=10)
        diag = p.eval('({rep:view.replayed.length, dirty:view.liveDirty, stale:view.historyStale,'
                      ' calls:__fetchCalls, queued:log.querySelectorAll(":scope > .you.queued").length,'
                      ' second:log.innerText.includes("Second reply"),'
                      ' main:log.querySelectorAll(":scope > .you:not(.queued)").length, refresh:Boolean(liveRefresh)})')
        assert diag == {'rep':4, 'dirty':True, 'stale':False, 'calls':2, 'queued':1,
                        'second':False, 'main':1, 'refresh':False}, diag
        p.eval("window.__fetchSeq=__s+1; show({type:'external', seq:__s+1, history:__h2, "
               "state:{...view.state, busy:false, elsewhere:true}, done:false})")
        p.wait_for('view.appliedSeq===__s+1 && !liveRefresh && !view.liveDirty', timeout=10)
        assert p.eval('[...log.querySelectorAll(":scope > .you.queued")].map(n=>n.dataset.raw)'
                      ' .filter(x=>x==="Same steer").length===3')
        assert p.eval('log.innerText.split("Second reply").length-1') == 1
        assert p.eval('view.replayed.length===9 && __fetchCalls>=2')
        assert not p.exceptions
    finally:
        p.eval('if (window.__origFetch) window.fetch=window.__origFetch; window.__origFetch=null; true')
        httpd.shutdown()
        httpd.server_close()

def test_refresh_does_not_mark_an_unseen_answered_card_as_rendered(tmp_path, isolated_home, page):
    """A completed question replaces its step with a receipt; that receipt must match the saved answers."""
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    p = page
    try:
        session.set_trust(tmp_path, True)
        c = hub.create(tmp_path)
        p.navigate(f'{server.address(httpd, hub)}#{c.dir.name}')
        p.wait_for('Boolean(view.state) && view.stream?.readyState===1 && !log.querySelector(".you")')
        p.eval(r"""(() => {
          const oldQ = [{title:'First format?', options:['CSV-OLD', 'JSON']}];
          const newQ = [{title:'Unseen format?', options:['CSV-NEW', 'JSON']}];
          window.__h1 = [{type:'user', text:'First main', queued:false, images:0, at:1700002100, pictures:[], n:0},
            {type:'tool', name:'request_user_input', args:{wait:true, questions:oldQ}, done:true, ok:true,
              status:'Answered', answers:[{question:'First format?', answer:'CSV-OLD'}], output:'ok',
              asked_at:1700002101, at:1700002102},
            {type:'tool', name:'request_user_input', args:{wait:true, questions:newQ}, done:false, ok:false,
              status:'stopped', at:1700002103}];
          window.__h2 = [__h1[0], __h1[1],
            {type:'tool', name:'request_user_input', args:{wait:true, questions:newQ}, done:true, ok:true,
              status:'Answered', answers:[{question:'Unseen format?', answer:'CSV-NEW'}], output:'ok',
              asked_at:1700002103, at:1700002104}];
          window.__snap = __h1;
          window.__s = (view.appliedSeq || 0) + 10;
          window.__fetchSeq = __s;
          window.__fetchCalls = 0;
          window.__origFetch = window.fetch;
          window.fetch = function(url) {
            if (String(url).includes('history=recent&turns=8')) {
              __fetchCalls++;
              return Promise.resolve(new Response(JSON.stringify({history: __snap, seq: __fetchSeq,
                state:{...view.state, busy:false, elsewhere:true}, older:null, previews:[]}),
                {status:200, headers:{'Content-Type':'application/json'}}));
            }
            return __origFetch.apply(this, arguments);
          };
          view.appliedSeq = __s;
          drawHistory(__h1, false);
          view.historyStale = true;
          view.liveDirty = true;
          setState({...view.state, busy:false, elsewhere:true});
          maybeRefreshLive();
        })()""")
        p.wait_for('__fetchCalls===1 && liveRefresh===null && !view.liveDirty', timeout=10)
        assert p.eval('[view.replayed.length, log.querySelectorAll(".you.reply[data-asked]").length,'
                      ' log.querySelectorAll(".step[data-kind=tool]:not(.shell)").length]') == [3, 1, 1]
        p.eval("window.__snap=__h2; show({type:'external', seq:__s, history:__h1, "
               "state:{...view.state, busy:false, elsewhere:true}, done:false})")
        p.wait_for('__fetchCalls===2 && liveRefresh===null', timeout=10)
        assert p.eval('[view.replayed.length, view.liveDirty, '
                      'log.querySelectorAll(".you.reply[data-asked]").length, '
                      'log.querySelectorAll(".step[data-kind=tool]:not(.shell)").length, '
                      'log.innerText.includes("CSV-NEW")]') == [3, True, 1, 1, False]
        p.eval("window.__fetchSeq=__s+1; show({type:'external', seq:__s+1, history:__h2, "
               "state:{...view.state, busy:false, elsewhere:true}, done:false})")
        p.wait_for('view.appliedSeq===__s+1 && !liveRefresh && !view.liveDirty', timeout=10)
        got = p.eval('({receipts:log.querySelectorAll(".you.reply[data-asked]").length,'
                     ' steps:log.querySelectorAll(".step[data-kind=tool]:not(.shell)").length,'
                     ' answers:[...log.querySelectorAll(".asked-answer")].map(n=>n.textContent),'
                     ' old:log.innerText.split("CSV-OLD").length-1, fresh:log.innerText.split("CSV-NEW").length-1})')
        assert got == {'receipts':2, 'steps':0, 'answers':['CSV-OLD','CSV-NEW'], 'old':1, 'fresh':1}, got
        diag = p.eval('({rep:view.replayed.length,dirty:view.liveDirty,stale:view.historyStale,'
                      ' main:log.querySelectorAll(":scope > .you:not([data-asked]):not(.queued)").length})')
        assert diag == {'rep':3, 'dirty':False, 'stale':False, 'main':1}, diag
        assert p.eval('__fetchCalls') >= 2
        assert not p.exceptions
    finally:
        p.eval('if (window.__origFetch) window.fetch=window.__origFetch; window.__origFetch=null; true')
        httpd.shutdown()
        httpd.server_close()


def test_refresh_accepts_a_skipped_wait_by_id_receipt_only_after_it_renders(tmp_path, isolated_home, page):
    """Waiting by ID carries no questions; a skipped receipt still shows the titles kept from the first call."""
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    p = page
    try:
        session.set_trust(tmp_path, True)
        c = hub.create(tmp_path)
        p.navigate(f'{server.address(httpd, hub)}#{c.dir.name}')
        p.wait_for('Boolean(view.state) && view.stream?.readyState===1 && !log.querySelector(".you")')
        p.eval(r"""(() => {
          const ask = '0123456789ab';
          const first = {type:'tool', name:'request_user_input',
            args:{wait:false, questions:[{title:'Q-one?'},{title:'Q-two?'}]},
            done:true, ok:true, status:'Asked', output:'Sent to the conversation', answers:[],
            request:ask, asked_at:1700002201, at:1700002201};
          const end = {type:'turn_end', status:'replied', summary:'', at:1700002204, turn:0};
          window.__h1 = [{type:'user', text:'Start', queued:false, images:0, at:1700002200, pictures:[], n:0},
            first, end];
          window.__h2 = [__h1[0], first, {type:'tool', name:'request_user_input',
            args:{request_id:ask, wait:true}, done:true, ok:true, status:'Skipped', output:'Skipped',
            answers:[], asked_at:1700002202, at:1700002203}, end];
          window.__snap = __h1;
          window.__s = (view.appliedSeq || 0) + 10;
          window.__fetchSeq = __s;
          window.__fetchCalls = 0;
          window.__origFetch = window.fetch;
          window.fetch = function(url) {
            if (String(url).includes('history=recent&turns=8')) {
              __fetchCalls++;
              return Promise.resolve(new Response(JSON.stringify({history: __snap, seq: __fetchSeq,
                state:{...view.state, busy:false, elsewhere:true}, older:null, previews:[]}),
                {status:200, headers:{'Content-Type':'application/json'}}));
            }
            return __origFetch.apply(this, arguments);
          };
          view.appliedSeq = __s;
          drawHistory(__h1, false);
          view.historyStale = true;
          view.liveDirty = true;
          setState({...view.state, busy:false, elsewhere:true});
          maybeRefreshLive();
        })()""")
        p.wait_for('__fetchCalls===1 && liveRefresh===null && !view.liveDirty', timeout=10)
        assert p.eval('[view.replayed.length, log.querySelectorAll(".step[data-kind=tool]").length,'
                      ' log.querySelectorAll(".you.reply[data-asked]").length]') == [3, 1, 0]
        p.eval("window.__snap=__h2; show({type:'external', seq:__s, history:__h1, "
               "state:{...view.state, busy:false, elsewhere:true}, done:false})")
        p.wait_for('__fetchCalls===2 && liveRefresh===null', timeout=10)
        assert p.eval('[view.replayed.length, view.liveDirty, log.querySelectorAll(".step[data-kind=tool]").length,'
                      ' log.querySelectorAll(".you.reply[data-asked]").length, '
                      'log.innerText.includes("Skipped")]') == [3, True, 1, 0, False]
        p.eval("window.__fetchSeq=__s+1; show({type:'external', seq:__s+1, history:__h2, "
               "state:{...view.state, busy:false, elsewhere:true}, done:false})")
        p.wait_for('view.appliedSeq===__s+1 && !liveRefresh && !view.liveDirty', timeout=10)
        got = p.eval('({receipts:log.querySelectorAll(".you.reply[data-asked]").length,'
                     ' steps:log.querySelectorAll(".step[data-kind=tool]").length,'
                     ' pairs:[...log.querySelectorAll(".you.reply[data-asked] .asked-question")]'
                     '.map(n=>n.textContent), skipped:Boolean(log.querySelector(".asked-skipped")),'
                     ' answers:log.querySelectorAll(".asked-answer").length,'
                     ' retitle:log.innerText.split("Q-one?").length-1})')
        assert got == {'receipts':1, 'steps':1, 'pairs':['Q-one?', 'Q-two?'], 'skipped':True,
                       'answers':0, 'retitle':1}, got
        assert p.eval('view.replayed.length===4 && !view.historyStale')
        assert p.eval('__fetchCalls') >= 2
        assert not p.exceptions
    finally:
        p.eval('if (window.__origFetch) window.fetch=window.__origFetch; window.__origFetch=null; true')
        httpd.shutdown()
        httpd.server_close()
