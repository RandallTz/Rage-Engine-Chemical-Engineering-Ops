"""A calculation ends when its client leaves (roadmap, U1 walkthrough): real server, real closed sockets.

Each case starts a run that lasts far longer than the test, closes the connection
while it is being computed and measures when the calculation itself returns. The
probe wraps the function each route calls, so it sees the worker thread, not the
HTTP exchange. Python callers and completed requests must not notice the check.
"""
import copy
import http.client
import json
from pathlib import Path
import socket
import sys
import threading
import time

import pytest
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

from backend import api_modelo, motor_ensamblaje_v2, v2_compatibility  # noqa: E402
from backend.main import app  # noqa: E402
from backend.v2_dispatch import EXECUTOR_ENV  # noqa: E402
from core.cancellation import Cancelled, check, stoppable  # noqa: E402
from core.compilador import flowsheet_network  # noqa: E402
from core.modelo import desde_ensamblaje_v2  # noqa: E402
from demo02_cstr import frozen_model  # noqa: E402
from flowsheet_inputs import flowsheet_model  # noqa: E402
from test_common_admission import request  # noqa: E402

SECONDS_TO_STOP = 10        # "a few seconds" with room for a loaded machine; the runs below last minutes


@pytest.fixture(scope='module')
def port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        number = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=number, log_level='warning'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        assert thread.is_alive()
        time.sleep(.05)
    yield number
    server.should_exit = True
    thread.join(20)


class Probe:
    """Wraps a calculation: when it starts, when it ends and what ended it."""

    def __init__(self, monkeypatch, module, name):
        self.started, self.ended, self.outcome = threading.Event(), threading.Event(), None
        original = getattr(module, name)

        def run(*args, **kwargs):
            self.started.set()
            try:
                value = original(*args, **kwargs)
                self.outcome = 'finished'
                return value
            except BaseException as error:
                self.outcome = type(error)
                raise
            finally:
                self.ended.set()
        monkeypatch.setattr(module, name, run)


def long_request():
    value = request(horizon='500')
    value['estudio']['muestras'] = 1001
    return value


def two_reactors():
    """Two published Demo 0.2 reactors in series; preparing them replays and lowers both recipes."""
    reactor = frozen_model()
    model = flowsheet_model(reactor, reactor, layout=False)
    record = model['flowsheet']
    del record['templates']['drum']
    record['instances'] = [row for row in record['instances'] if row['id'] != 'D1']
    record['connections'] = [{'id': 's1', 'from': {'instance': 'R1', 'port': 'product'},
                              'to': {'instance': 'R2', 'port': 'feed'}}]
    record['exposures'] = [row for row in record['exposures'] if row['instance'] != 'D1']
    return model


def leave_while_computing(port, path, body, probe, computing=2.):
    connection = http.client.HTTPConnection('127.0.0.1', port)
    connection.request('POST', path, json.dumps(body), {'Content-Type': 'application/json'})
    assert probe.started.wait(60)
    time.sleep(computing)
    assert not probe.ended.is_set(), f'The run must outlast the client: {probe.outcome}'
    connection.close()
    left = time.monotonic()
    assert probe.ended.wait(SECONDS_TO_STOP), 'The calculation continued after the client left.'
    print(f'{path}: stopped {time.monotonic() - left:.2f} s after the disconnect')
    assert probe.outcome is Cancelled


def test_model_run_stops(port, monkeypatch):
    probe = Probe(monkeypatch, api_modelo, 'resolver')
    leave_while_computing(port, '/modelo/resolver', {'modelo': desde_ensamblaje_v2(long_request())}, probe)


@pytest.mark.parametrize('mode, module, name', [('common', v2_compatibility, 'resolve'),
                                                ('native', motor_ensamblaje_v2, 'resolver_v2')])
def test_assembly_run_stops(port, monkeypatch, mode, module, name):
    monkeypatch.setenv(EXECUTOR_ENV, mode)
    probe = Probe(monkeypatch, module, name)
    leave_while_computing(port, '/motor/ensamblajes/resolver', long_request(), probe)


def test_flowsheet_preparation_stops(port, monkeypatch):
    probe = Probe(monkeypatch, flowsheet_network, 'prepare')
    body = {'format': 'rage.flowsheet-execution.request', 'version': 1, 'model': two_reactors(), 'mode': 'dynamic'}
    leave_while_computing(port, '/modelo/flowsheet-execution', body, probe, computing=5.)


def test_completed_requests_are_unchanged(port):
    value = request(horizon='1')
    model = desde_ensamblaje_v2(value)
    for path, body, expected in [
            ('/modelo/resolver', {'modelo': model}, api_modelo.resolver_modelo({'modelo': copy.deepcopy(model)})),
            ('/motor/ensamblajes/resolver', value, v2_compatibility.resolve(copy.deepcopy(value)))]:
        connection = http.client.HTTPConnection('127.0.0.1', port)
        connection.request('POST', path, json.dumps(body), {'Content-Type': 'application/json'})
        response = connection.getresponse()
        answer = json.loads(response.read())
        assert response.status == 200, answer
        answer.pop('executionProvenance', None)
        assert answer == json.loads(json.dumps(expected))
    # A located rejection keeps its status and body, and the body stays required.
    connection.request('POST', '/modelo/resolver', '{}', {'Content-Type': 'application/json'})
    response = connection.getresponse()
    assert response.status == 422 and 'modelo' in response.read().decode()
    connection.request('POST', '/modelo/resolver')
    response = connection.getresponse()
    assert response.status == 422 and response.read()


def test_check_acts_only_inside_its_own_scope():
    check()
    asked = []
    with stoppable(lambda: bool(asked)):
        check()
        asked.append(True)
        with pytest.raises(Cancelled):
            check()
        other = threading.Thread(target=lambda: (check(), asked.append('free')))
        other.start()
        other.join()
        assert asked[-1] == 'free'      # a thread with its own work (a run session) is not in this scope
    check()
    assert not issubclass(Cancelled, Exception)
