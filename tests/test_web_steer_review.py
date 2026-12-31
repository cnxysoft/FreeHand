"""Extra behavioural gate for 9738b73. Put in tests/ of an isolated snapshot, use pytest --require-browser -s.
No model: real controller, synthetic journal + delivered callback, real SSE, untouched recent-page HTTP responses.
"""
import json
import threading
import pytest
import test_web_e2e as e2e
from freehand import control, server, session


@pytest.mark.parametrize('pattern', ['plain', 'once', 'every4'])
def test_recent_window_after_delivered_steer(tmp_path, isolated_home, chrome_binary, pattern):
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    p = e2e.CDPPage(chrome_binary)
    cap = control.HistoryIndex.LIVE_TURNS
    try:
        session.set_trust(tmp_path, True)
        c = hub.create(tmp_path)
        journal = c.dir / 'log' / 'journal.jsonl'
        journal.parent.mkdir(exist_ok=True, parents=True)
        p.navigate(f'{server.address(httpd, hub)}#{c.dir.name}')
        p.wait_for('Boolean(view.state) && view.stream?.readyState===1 && !log.querySelector(".you")')
        # Count requests only. No mocked responses, no direct DOM mutations/forced folding.
        p.eval("""(()=>{const fetch0=window.fetch;window.__recent=0;
          window.fetch=function(url){if(String(url).includes('history=recent&turns='))__recent++;
          return fetch0.apply(this,arguments)};return true;})()""")
        samples = {}
        delivered = {}
        def turn(i):
            marked = (pattern == 'every4' and i % 4 == 0) or (pattern == 'once' and i == cap)
            q, a, insert = f'q{i}!', f'answer{i}!', f'clarification{i}!'
            rows = [dict(kind='user', text=q)]
            if marked:
                rows.append(dict(kind='user', text=insert, queued=True, steered=True))
            rows.extend([dict(kind='assistant', text=a, turn=i-1), dict(kind='turn_end', status='replied', summary='', turn=i-1)])
            before = p.eval('__recent')
            with c.lock:
                with journal.open('a', encoding='utf-8') as stream:
                    for j, row in enumerate(rows):
                        stream.write(json.dumps(dict(ts=1700000000+i*4+j, **row))+'\n')
                c.mine()
            c.emit(dict(type='user', text=q, n=i-1))
            c.emit(dict(type='model_call', turn=i-1))
            if marked:
                delivered[i] = insert
                c.observe('delivered', dict(text=insert, steered=True))
            for ev in [dict(type='text', delta=a), dict(type='block_end'),
                       dict(type='turn_end', status='replied', summary='', turn=i-1), dict(type='idle', state=c.state())]:
                c.emit(ev)
            p.wait_for(f"view.appliedSeq==={c.seq} && __recent>{before} && !liveRefresh && !atWork(view.state)"
                       f" && nearBottom() && !view.paced.size && log.innerText.includes('{a}')", timeout=6)
            if i in (1,8,9,12,15,16,24,32,40):
                stats = p.eval("""({main:log.querySelectorAll(':scope > .you:not(.queued)').length,
                   extra:log.querySelectorAll(':scope > .you.queued').length,earlier:!!log.querySelector('.earlier'),
                   dirty:view.liveDirty, answers:log.querySelectorAll('.say:not(.finish)').length,
                   nodes:log.querySelectorAll('*').length, requests:__recent})""")
                samples[i]=stats
        for i in range(1,33):
            turn(i)
        for i in range(33,41):
            if pattern=='every4':
                pattern='recovery'
            turn(i)
        print('SAMPLES',pattern,json.dumps(samples))
        assert not p.exceptions and not p.console_errors
        assert samples[40]['main']==cap
        assert samples[32]['main']<=cap and samples[32]['earlier'], samples[32]
        if pattern=='recovery':
            assert samples[32]['extra']==2
        p.eval("document.querySelector('.earlier').click()")
        p.wait_for("log.querySelectorAll(':scope > .you:not(.queued)').length===40 && "
                   "!log.querySelector('.earlier') && !liveRefresh && !view.liveDirty", timeout=10)
        expected = []
        for i in range(1, 41):
            expected.append(f'q{i}!')
            if i in delivered:
                expected.append(delivered[i])
            expected.append(f'answer{i}!')
        assert p.eval("[...log.querySelectorAll(':scope > .you, .say:not(.finish)')].map(e=>e.dataset.raw)") == expected
        assert not p.exceptions and not p.console_errors
    finally:
        p.close()
        httpd.shutdown()
        httpd.server_close()
