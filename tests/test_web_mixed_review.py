"""Drop into a FreeHand tests/ directory, then run with --require-browser. Uses synthetic data only."""
import json
import threading

import pytest
import test_web_e2e as e2e
from freehand import server, session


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
