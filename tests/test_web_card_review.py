"""Same window test but using Freehand's question UI, not agent steering.
Run from tests/ in isolated snapshots, with local fake model and real controller.
"""
import json
import test_web_e2e as e2e
from fakes import FakeResponses, call, say
from freehand import control


def test_live_window_after_answered_cards(tmp_path, isolated_home, chrome_binary):
    p = e2e.CDPPage(chrome_binary)
    n, cap = 12, control.HistoryIndex.LIVE_TURNS
    script = []
    for j in range(1, n + 1):
        if j % 4 == 0:
            opts = [{'title': f'Format {j}?', 'options': [f'CSV-{j}', 'JSON']}]
            script.append([call('request_user_input', j, questions=opts, wait=True)])
        script.append([say(f'Result-{j}-end')])
    srv = FakeResponses(script)
    httpd = e2e._serve_page(tmp_path, srv, p)
    try:
        samples = []
        for i in range(1, n + 1):
            e2e._type(p, f'Main-{i}-end')
            e2e._press(p, 'Enter', 13)
            if i % 4 == 0:
                p.wait_for("!$('questions').hidden && document.querySelector('.answer-choice') !== null", timeout=10)
                p.eval("document.querySelector('.answer-choice').click()")
                p.wait_for("!document.querySelector('.question-actions .btn').disabled")
                p.eval("document.querySelector('.question-actions .btn').click()")
                p.wait_for("$('questions').hidden")
            p.wait_for(f"log.textContent.includes('Result-{i}-end') && !view.sending && !view.paced.size "
                       " && !atWork(view.state) && !liveRefresh && nearBottom() && view.stream?.readyState===1",timeout=12)
            samples.append(p.eval("""({main:log.querySelectorAll(':scope > .you:not(.queued):not(.reply)').length,
                cards:log.querySelectorAll(':scope > .you.reply').length,
                answers:log.querySelectorAll('.say:not(.finish)').length,dirty:view.liveDirty,
                earlier:!!log.querySelector('.earlier')})"""))
        items = p.eval("[...log.querySelectorAll('.you:not(.reply), .say:not(.finish)')].map(e=>e.dataset.raw)")
        cards = p.eval("[...log.querySelectorAll(':scope > .you.reply')].map(e=>e.textContent)")
        print('CARDS', json.dumps(dict(counts=samples, items=items, replies=cards, calls=len(srv.requests))))
        assert not p.exceptions and not p.console_errors
        assert len(srv.requests) == n + n // 4
        for j in range(4, n + 1, 4):
            assert f'CSV-{j}' in json.dumps(srv.requests[j+j//4-1]['input'])
        assert all(f'CSV-{j}' in ' '.join(cards) for j in range(n-cap+1, n+1) if j % 4 == 0)
        assert samples[-1]['main'] == cap and samples[-1]['earlier'], samples[-1]
        assert len(cards) == sum(j % 4 == 0 for j in range(n-cap+1, n+1))
        assert items == [msg for j in range(n-cap+1, n+1) for msg in (f'Main-{j}-end', f'Result-{j}-end')]
        p.eval("document.querySelector('.earlier').click()")
        p.wait_for("log.querySelectorAll(':scope > .you:not(.reply)').length===12 && "
                   "log.querySelectorAll(':scope > .you.reply').length===3 && !log.querySelector('.earlier') "
                   "&& !liveRefresh && !view.liveDirty", timeout=10)
        assert p.eval("[...log.querySelectorAll(':scope > .you:not(.reply), .say:not(.finish)')].map(e=>e.dataset.raw)") == [
            msg for j in range(1, n+1) for msg in (f'Main-{j}-end', f'Result-{j}-end')]
        chosen = p.eval("[...log.querySelectorAll(':scope > .you.reply')].map(e=>e.textContent)")
        assert all(f'CSV-{j}' in ' '.join(chosen) for j in (4, 8, 12)), chosen
        assert not p.exceptions and not p.console_errors
    finally:
        p.close()
        httpd.shutdown()
        httpd.server_close()
        srv.close()
