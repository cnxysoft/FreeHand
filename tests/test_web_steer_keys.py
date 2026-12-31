"""Drop in the candidate tests/ subtree. Uses the project's loopback fake provider, actual composer + agent."""
import json
import pytest
from fakes import FakeResponses, call, say
import test_web_e2e as e2e
from freehand import control


@pytest.mark.parametrize('insert', [False, True], ids=['same-tools-no-steer','enter-during-tool'])
def test_window_after_real_enter(tmp_path, isolated_home, chrome_binary, insert):
    p = e2e.CDPPage(chrome_binary)
    script = []
    n = 12
    cap = control.HistoryIndex.LIVE_TURNS
    for i in range(1,n+1):
        if i % 4 == 0:
            script.append([call('bash', i, command='sleep 1.5', description='Pause for synthetic input', timeout_s=6)])
        script.append([say(f'Result-{i}-end')])
    srv = FakeResponses(script)
    httpd = e2e._serve_page(tmp_path,srv,p)
    try:
        def send(msg):
            e2e._type(p,msg)
            e2e._press(p,'Enter',13)
        samples = []
        for i in range(1,n+1):
            send(f'Main-{i}-end')
            if i % 4 == 0 and insert:
                p.wait_for("!view.sending && Boolean(log.querySelector('[data-kind=tool].running'))",timeout=10)
                send(f'Steer-{i}-end')
                p.wait_for(f"Array.from(log.querySelectorAll('.you.queued')).some(e=>e.dataset.raw==='Steer-{i}-end')",timeout=10)
            p.wait_for(f"log.textContent.includes('Result-{i}-end') && !view.sending && !view.paced.size "
                       " && !atWork(view.state) && !liveRefresh && nearBottom() && view.stream?.readyState===1",timeout=12)
            samples.append(p.eval("""({main:log.querySelectorAll(':scope > .you:not(.queued)').length,
                 extra:log.querySelectorAll(':scope > .you.queued').length,answers:log.querySelectorAll('.say:not(.finish)').length,
                 dirty:view.liveDirty, earlier:!!log.querySelector('.earlier')})"""))
        items = p.eval("[...log.querySelectorAll(' .you, .say:not(.finish)')].map(e=>e.dataset.raw)")
        print('KEYS', insert, json.dumps(dict(counts=samples, items=items, calls=len(srv.requests))))
        assert not p.exceptions and not p.console_errors
        assert len(srv.requests)==n+n//4
        for j in range(4,n+1,4):
            if insert:
                assert f'Steer-{j}-end' in json.dumps(srv.requests[j+j//4-1]['input'])
        expected = []
        for j in range(n-cap+1,n+1):
            expected.append(f'Main-{j}-end')
            if j % 4 == 0 and insert:
                expected.append(f'Steer-{j}-end')
            expected.append(f'Result-{j}-end')
        assert samples[-1]['main']==cap and samples[-1]['earlier'], samples[-1]
        assert items==expected
        p.eval("document.querySelector('.earlier').click()")
        p.wait_for("log.querySelectorAll(':scope > .you:not(.queued)').length===12 && !log.querySelector('.earlier') "
                   "&& !liveRefresh && !view.liveDirty", timeout=10)
        expected = []
        for j in range(1, n+1):
            expected.append(f'Main-{j}-end')
            if j % 4 == 0 and insert:
                expected.append(f'Steer-{j}-end')
            expected.append(f'Result-{j}-end')
        assert p.eval("[...log.querySelectorAll('.you, .say:not(.finish)')].map(e=>e.dataset.raw)") == expected
        assert not p.exceptions and not p.console_errors
    finally:
        p.close()
        httpd.shutdown()
        httpd.server_close()
        srv.close()
