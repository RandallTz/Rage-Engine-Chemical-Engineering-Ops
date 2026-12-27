"""Custom typed relations through the public authoring route, as the Model editor sends them (F4 client review).

    python -m pytest -q tests/test_custom_relation_route.py
"""
import asyncio
import copy
import re
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from backend.api_modelo import router  # noqa: E402

app = FastAPI()
app.include_router(router)
EMPTY = {'format': 'rage.fundamental-equations', 'version': 3, 'modelId': 'relation-review',
         'materialJournal': {'origin': 'recorded', 'operations': []}, 'ports': [],
         'definition': {'format': 'rage.equation-workbench', 'version': 1, 'operations': [], 'cursor': 0}}
UNITS = {'a': 'K', 'b': 'K', 'Tc': 'K', 'p': 'Pa', 'k': '1', 'Q': 'W', 'UA': 'W/K'}


class Editor:
    """Sends what the editor sends: quantities appear in text through their current listed identifiers."""

    def __init__(self):
        self.draft, self.report = copy.deepcopy(EMPTY), None

    def post(self, operation):
        async def send():
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
                return await client.post('/modelo/equation-workbench', json={'draft': self.draft, 'action': {
                    'kind': 'append', 'operation': {'family': 'thermodynamics', **operation}}})
        return asyncio.run(send())

    def record(self, operation):
        response = self.post(operation)
        assert response.status_code == 200, response.text
        self.report = response.json()
        self.draft['definition'] = self.report['definition']
        return self.report

    def text(self, expression):
        alias = {q['name']: q['input'] for q in self.report['quantities']}
        return re.sub(r'\b(' + '|'.join(UNITS) + r')\b', lambda m: alias[m[0]], expression)

    def relation(self, left, right, **fields):
        return {'kind': 'declare_relation', 'left': self.text(left), 'right': self.text(right), 'relationKind': 'constitutive',
                'reason': 'Client review', **fields}


@pytest.fixture(scope='module')
def editor():
    value = Editor()
    for name, unit in UNITS.items():
        value.record({'kind': 'declare_symbol', 'name': name, 'unit': unit})
    return value


@pytest.mark.parametrize('left, right, condition', [
    ('Q', 'UA*(a-b)', None), ('k', 'exp(a/b)', 'neq 0'), ('k', 'log(a/b)', '> 0'), ('k', 'k^0.5', 'geq 0'), ('k', 'max(k,2)', None)])
def test_valid_relations_are_recorded_with_their_conditions(editor, left, right, condition):
    response = editor.post(editor.relation(left, right))
    assert response.status_code == 200, response.text
    row = response.json()['equations'][-1]
    assert row['kind'] == 'constitutive' and (condition is None or any(condition in text for text in row['derivation']['assumptions']))


@pytest.mark.parametrize('left, right, message', [
    ('a', 'b+p', 'incompatible dimensions'), ('a', 'p', 'incompatible dimensions'), ('k', 'exp(a)', 'dimensionless argument'),
    ('a', 'max(b,p)', 'incompatible dimensions'), ('a', 'a', 'is an identity'), ('k', 'k+1', 'inconsistent'), ('k', '1/0', 'Division by zero'),
    ('k', 'a/(b-b)', 'Division by zero'), ('k', 'log(-1)', 'positive argument'), ('k', 'sqrt(-1)', 'not real'), ('k', '2^k', 'numeric exponent'),
    ('a', 'zz', 'Unknown quantity zz.'), ('a', 'b+zz*0', 'Unknown quantity zz.'), ('k', 'foo(k)', 'Unknown quantity foo.'), ('a', 'b+', 'incomplete'),
    ('a', '(b', 'not closed'), ('a', 'b;import os', 'Unsupported text'), ('k', '1e400', 'too large'), ('k', '1e-400*k', 'too small'),
    ('k', '(1+k)^20000', 'Powers above 100'), ('k', '((1+k)^50)^-50', 'Powers above 100'),
    # Bounded on the syntax tree, before any exact arithmetic (review findings R-2 and R-4).
    ('k', '(1+k)^(10000+10000)', 'operation.8: Powers above 100'), ('k', '(1+k)^(2*10000)', 'Powers above 100'), ('k', 'k*9^9^9', 'Powers above 100'),
    ('k', 'k*10^(1000*1000)', 'Powers above 100'), ('k', '(1+k)^(k-k+10000)', 'without quantities'),
    ('k', '(1+k+a/b+a/Tc+b/Tc+a*b/Tc^2)^40', 'more than 600 terms'), ('k', '(1/(1+k)+1/(1+a/b)+1/(1+a/Tc)+1/(1+b/Tc))^4', 'more than 600 terms'),
    ('k', 'exp((1+k)^90)*(1+k)^90', 'more than 20 terms'), ('k', 'k*(1e300)^100', 'too long for exact arithmetic'),
    ('k', 'exp(exp(exp(1000)))*k', 'too large to represent'), ('k', '('*200+'k'+')'*200, 'nested too deeply'),
    ('k', 'k+0.'+'0'*330+'1', 'too small')])
def test_invalid_relations_are_rejected_in_plain_english(editor, left, right, message):
    started = time.time()
    response = editor.post(editor.relation(left, right))
    assert response.status_code == 422, response.text
    detail = response.json()['detail']['message']
    assert message in detail and not re.search(r'\bx[0-9a-f]{10}\b', detail), detail
    assert detail.isascii() and time.time() - started < 10   # the client gives up after 30 s


@pytest.mark.parametrize('right', ['(1+k)^(50+50)', 'exp(k^2)^60', '(1+k)^20*(1+a/b)^20', '(1/(1+k)+1/(1+a/b)+1/(1+a/Tc))^2',
                                   'k*1.013^60', 'k^(1/3)', '2+3*k+0e5', 'exp(-15000)*exp(50*k)', '1/(1+k)^2+k/(1+k)^3'])
def test_admitted_expressions_are_answered_in_time(editor, right):
    started = time.time()
    response = editor.post(editor.relation('k', right))
    assert response.status_code == 200 and time.time() - started < 30, response.text


def test_a_saved_history_is_not_subject_to_the_new_bounds():
    """Review finding R-5: the bounds judge new operations; a recorded one replays as it did."""
    editor = Editor()
    for name in ('k', 'Q'):
        editor.record({'kind': 'declare_symbol', 'name': name, 'unit': UNITS[name]})
    editor.record(editor.relation('k', '2+3*k'))
    saved = editor.draft['definition']['operations'][-1]
    saved['right'] = saved['right'].replace('3*', '1e-400*')
    editor.record({'kind': 'declare_symbol', 'name': 'later', 'unit': '1'})
    assert '1e-400' in editor.draft['definition']['operations'][-2]['right']


def test_an_unknown_endpoint_unit_is_rejected_in_english():
    editor = Editor()
    for name in ('a', 'b', 'Tc'):
        editor.record({'kind': 'declare_symbol', 'name': name, 'unit': 'K'})
    editor.record(editor.relation('a', 'b+Tc'))
    quantity = next(q['id'] for q in editor.report['quantities'] if q['name'] == 'Tc')
    response = editor.post({'kind': 'declare_domain', 'sources': ['operation.4'], 'symbol': quantity, 'domain': 'interval', 'lower': '273',
                            'upper': '303', 'lowerOpen': False, 'upperOpen': False, 'endpointUnit': 'foo', 'reason': 'Range'})
    assert response.status_code == 422
    assert response.json()['detail']['message'] == 'The endpoint unit "foo" is not recognized or has no supported exact conversion.'


@pytest.mark.parametrize('name, unit, message', [
    ('w', 'kg^999999999', 'is not recognized'), ('w', 'foo', 'The unit "foo" is not recognized'), ('w', 'degC', 'Affine units'), ('a', 'K', 'distinct'),
    ('e', '1', 'reserved'), ('pi', '1', 'reserved'), ('log', '1', 'reserved'), ('q_3', 'K', 'reserved'), ('x0123456789', 'K', 'reserved')])
def test_new_quantities_need_a_known_unit_and_a_name_the_editor_can_read(editor, name, unit, message):
    response = editor.post({'kind': 'declare_symbol', 'name': name, 'unit': unit})
    assert response.status_code == 422 and message in response.json()['detail']['message'], response.text


def test_domains_of_a_relation(editor):
    local = copy.deepcopy(editor)
    law = 'operation.' + str(local.record(local.relation('a', 'b+Tc'))['definition']['cursor'])
    quantity = next(q['id'] for q in local.report['quantities'] if q['name'] == 'Tc')
    domain = {'kind': 'declare_domain', 'sources': [law], 'symbol': quantity, 'domain': 'interval', 'lower': '273', 'upper': '303',
              'lowerOpen': False, 'upperOpen': False, 'endpointUnit': 'K', 'reason': 'Correlation range'}
    for change, message in (({'endpointUnit': 'Pa'}, 'incompatible dimensions'), ({'endpointUnit': 'degC'}, 'Affine'), ({'lower': '400'}, 'empty or reversed'),
                            ({'lower': 'nan'}, 'finite')):
        response = local.post({**domain, **change})
        assert response.status_code == 422 and message in response.json()['detail']['message'], response.text
    premise = 'operation.' + str(local.record(domain)['definition']['cursor'])
    assert local.post(local.relation('Q', 'UA*Tc', domains=[premise])).status_code == 200
    for operation, message in ((local.relation('a', '2*b', domains=[premise]), 'must occur in the relation'),
                               (local.relation('Tc', 'a', domains=[law]), 'typed domain condition'), ({**domain, 'lower': '400', 'upper': '500'}, 'contradictory')):
        response = local.post(operation)
        assert response.status_code == 422 and message in response.json()['detail']['message'], response.text


def test_a_repeated_relation_and_a_self_substitution_are_rejected_where_they_are_recorded(editor):
    local = copy.deepcopy(editor)
    law = 'operation.' + str(local.record(local.relation('a', 'b+Tc'))['definition']['cursor'])
    for operation in (local.relation('a', 'b+Tc'), local.relation('a', 'Tc + b'), local.relation('b+Tc', 'a', reason='Same law, other text')):
        response = local.post(operation)
        assert response.status_code == 422, response.text
        assert 'already recorded as ' + law + '.' in response.json()['detail']['message']
    symbol = next(q['id'] for q in local.report['quantities'] if q['name'] == 'a')
    itself = {'kind': 'substitute', 'sources': [law], 'relation': law, 'symbol': symbol}
    response = local.post(itself)
    assert response.status_code == 422 and law + ' cannot be substituted into itself' in response.json()['detail']['message'], response.text
    # Not repetitions: another law for the same quantity, another family (equations combine within one family), and an undone law.
    other = 'operation.' + str(local.record(local.relation('a', 'b-Tc'))['definition']['cursor'])
    assert local.post({**itself, 'sources': [other]}).status_code == 200
    assert local.post({**local.relation('a', 'b+Tc'), 'family': 'energy'}).status_code == 200
    local.draft['definition']['cursor'] = int(law.split('.')[1]) - 1
    assert local.post(local.relation('a', 'b+Tc')).status_code == 200


def test_a_history_with_a_repeated_relation_still_opens():
    from core.modelo.equation_workbench import describe
    from test_f3_steady_state import polynomial_case
    model = polynomial_case(('u-v', 'v-1'))
    definition = copy.deepcopy(model['motores']['equationWorkbench'])
    repeated = next(op for op in definition['operations'] if op['kind'] == 'declare_relation')
    definition['operations'] = definition['operations'][:definition['cursor']] + [copy.deepcopy(repeated)]
    definition['cursor'] += 1
    assert describe(model, definition)['equations'][-1]['id'] == 'operation.' + str(definition['cursor'])


def test_relations_that_define_each_other_are_named_at_solve():
    from core.compilador.derived import source_signature
    from core.compilador.steady import LoweringError, SteadySystem
    from m1_acceptance import SharedAuthor
    from test_f3_steady_state import polynomial_case
    model = polynomial_case(('u-v', 'v-1'))
    author = SharedAuthor(model)
    author.definition = copy.deepcopy(model['motores']['equationWorkbench'])
    author.refresh()
    for name in ('first', 'second', 'third'):
        author.append('declare_symbol', name=name, unit='1')
    author.relation('first', '2*second+u', 'Cycle', kind='constitutive')
    author.relation('second', 'first/3+1', 'Cycle', kind='constitutive')
    author.relation('third', 'first', 'Consumer of the cycle, not part of it', kind='constitutive')
    model, replayed, _ = author.finish({})
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model, replayed)
    with pytest.raises(LoweringError) as caught:
        SteadySystem(model)
    [row] = caught.value.diagnostics
    assert row['code'] == 'cyclic_reconstruction' and row['message'].endswith('through each other: first, second.')
