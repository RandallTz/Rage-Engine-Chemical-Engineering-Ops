"""Package volumes without a reaction: their recorded stream relations are compared with the package.

The balances hold for any stream law, so each wrong relation below used to be solved without a message.
"""
import copy

import numpy as np
import pytest
import sympy as sp

import derived_closure_inputs as inputs
from core.compilador.derived import DerivedSystem
from core.compilador.derived_graph import LoweringError
from core.compilador.steady import SteadySystem
from core.modelo import leer_modelo_comun
from core.modelo.steady_transform import prepare_steady_transform
from derived_reactor_inputs import LIQUID_POLICY

FEED, VENT, ORIFICE, ENTHALPY = 'Prescribed feed rate', 'the vent draws', 'the orifice draws', 'Stream specific enthalpy from the package'


def drum(monkeypatch, reason=None, position=0, change=None, **options):
    """The flash drum with the right side of one declared relation changed."""
    original, seen = inputs.SharedAuthor.append, []

    def append(self, kind, family='matter', **fields):
        if reason and kind == 'declare_relation' and reason in fields.get('reason', ''):
            seen.append(fields['right'])
            if len(seen) == position:
                fields['right'] = change(fields['right'], seen)
        return original(self, kind, family, **fields)
    monkeypatch.setattr(inputs.SharedAuthor, 'append', append)
    model = inputs.select_drum(*inputs.author_drum(**options))
    assert reason is None or len(seen) >= position
    return model


@pytest.mark.parametrize('reason, position, change, code, stream', [
    (ENTHALPY, 1, lambda s, _: '1.001*' + s, 'stream_enthalpy_mismatch', 'feed'),
    (ENTHALPY, 2, lambda s, _: '1.001*' + s, 'stream_enthalpy_mismatch', 'vapour'),
    (ENTHALPY, 3, lambda s, _: '1.001*' + s, 'stream_enthalpy_mismatch', 'liquid'),
    (ENTHALPY, 3, lambda s, seen: seen[1], 'stream_enthalpy_mismatch', 'liquid'),
    (FEED, 2, lambda s, _: '1.01*' + s, 'stream_composition_mismatch', 'feed'),
    (VENT, 1, lambda s, _: '1.01*' + s, 'stream_composition_mismatch', 'vapour'),
    (ORIFICE, 2, lambda s, _: '0*' + s, 'stream_composition_mismatch', 'liquid'),
], ids=['feed enthalpy', 'vapour enthalpy', 'liquid enthalpy', 'enthalpy of the other phase', 'feed 2', 'vapour 1', 'liquid 2 zero'])
def test_a_wrong_stream_relation_of_a_drum_is_refused_and_named(reason, position, change, code, stream, monkeypatch):
    with pytest.raises(LoweringError) as error:
        DerivedSystem(drum(monkeypatch, reason, position, change))
    found = error.value.diagnostics[0]
    assert (found['code'], found['streamId']) == (code, stream) and found['equationId'].startswith('operation.')


@pytest.mark.parametrize('options', [{}, {'donor_presence': False}, {'vapour': False}])
def test_the_correct_drum_is_admitted(options, monkeypatch):
    report = DerivedSystem(drum(monkeypatch, **options)).report['derivedExecution']
    assert 'flowLaws' not in report


def test_the_steady_route_refuses_the_same_relation(monkeypatch):
    from core.compilador import stream_relations
    model = drum(monkeypatch, ENTHALPY, 1, lambda s, _: '1.001*' + s)
    with monkeypatch.context() as patch:
        patch.setattr(stream_relations, 'check_package_streams', lambda system: None)
        steady = prepare_steady_transform(model)['model']
    with pytest.raises(LoweringError) as error:
        SteadySystem(copy.deepcopy(steady))
    assert error.value.diagnostics[0]['code'] == 'stream_enthalpy_mismatch'


OWNER = inputs.OWNER


def bind(model, values):
    """Give data to the quantities that a changed relation introduced."""
    from core.mathematics.dimensions import catalog
    from core.modelo.equation_workbench import build
    replayed = build(model)
    names = {str(q): key for key, q in {**catalog(replayed.graph, replayed.units), **replayed.introduced}.items()}
    selection = model['motores']['derivedExecution']
    for name, (value, unit) in values.items():
        selection['parameters'][names[name]] = inputs._datum(model, 'extra.' + name, value, unit)
    selection['sourceSignature'] = inputs.source_signature(model, replayed)
    return model


def restated(monkeypatch, right, values=None, options=None, source=None):
    """The drum with relations rewritten: right(reason, position, text, quantity) gives the new right side."""
    values, original, count = values or {}, inputs.SharedAuthor.append, {}

    def append(self, kind, family='matter', **fields):
        if not count:
            count['started'] = 1
            for name, (_, unit) in values.items():
                original(self, 'declare_symbol', name=name, unit=unit)
        if kind == 'declare_relation':
            for reason in (FEED, VENT, ORIFICE, ENTHALPY):
                if reason in fields.get('reason', ''):
                    count[reason] = count.get(reason, 0) + 1
                    fields['right'] = right(reason, count[reason], fields['right'], self.quantity) or fields['right']
        return original(self, kind, family, **fields)
    monkeypatch.setattr(inputs.SharedAuthor, 'append', append)
    if source:
        monkeypatch.setattr(inputs, 'drum_source', source)
    return bind(inputs.select_drum(*inputs.author_drum(**(options or {}))), values)


def symbol(name):
    return sp.Function(name + '__' + OWNER)(inputs.T)


def phase(q, name, label):
    return q(sp.Function(f'phase_{name}__{OWNER}__{label}')(inputs.T))


def rates(model):
    system = DerivedSystem(model)
    return np.array(system.rhs(0., system.initial()), float)


LIQUID = {'vapour': False, 'policy': LIQUID_POLICY, 'journal_extra': ('liquid_only',)}


@pytest.mark.parametrize('position, options, form', [
    (2, {}, lambda q: f"({phase(q, 'u', 'V')}+{q(symbol('P'))}*{phase(q, 'v', 'V')})/{phase(q, 'M', 'V')}"),
    (2, LIQUID, lambda q: f"({phase(q, 'u', 'L')}+{q(symbol('P'))}*{phase(q, 'v', 'L')})/{phase(q, 'M', 'L')}"),
    (2, LIQUID, lambda q: f"{q(symbol('H'))}/({q(sp.Function('m__' + OWNER + '__1')(inputs.T))}+{q(sp.Function('m__' + OWNER + '__2')(inputs.T))})"),
], ids=['u + P v of the vapour', 'u + P v of the liquid', 'H/m of one phase'])
def test_a_correct_enthalpy_in_another_form_is_admitted(position, options, form, monkeypatch):
    with monkeypatch.context() as patch:
        usual = rates(drum(patch, **options))
    change = lambda reason, count, text, q: form(q) if (reason, count) == (ENTHALPY, position) else None
    found = rates(restated(monkeypatch, change, options=options))
    assert np.allclose(found, usual, rtol=1e-9)


def test_an_enthalpy_law_with_several_regimes_is_compared_in_each(monkeypatch):
    values = {'rA': (.05, 'kg/s'), 'rB': (.01, 'kg/s')}
    law = lambda reason, count, text, q: text + '*(1+max(rA-4*rB,0*rA)/rA)' if (reason, count) == (ENTHALPY, 1) else None
    with pytest.raises(LoweringError) as error:
        DerivedSystem(restated(monkeypatch, law, values))
    found = error.value.diagnostics[0]
    assert (found['code'], found['streamId']) == ('stream_enthalpy_mismatch', 'feed')


def test_a_stream_without_a_declared_state_runs_with_a_published_notice(monkeypatch):
    source = inputs.drum_source

    def without_exterior(data, **options):
        model = source(data, **options)
        next(s for s in model['corrientes'] if s['id'] == 'feed').pop('estadoExterior')
        for key in ('feed.T', 'feed.P'):
            model['datos'].pop(key, None)
        return leer_modelo_comun(model)
    quantity = inputs.SharedAuthor.quantity
    monkeypatch.setattr(inputs.SharedAuthor, 'quantity', lambda self, q: '0' if 'inlet_' in str(q) else quantity(self, q))
    values = {'wF1': (.2212, '1'), 'wF2': (.7788, '1'), 'hF': (-1.4e7, 'J/kg')}
    change = lambda reason, count, text, q: f'feedRate*wF{count}' if reason == FEED else 'hF' if (reason, count) == (ENTHALPY, 1) else None
    system = DerivedSystem(restated(monkeypatch, change, values, source=without_exterior))
    # frontend/verificar_derived_lifecycle.mjs reads a row of this shape
    assert system.report['derivedExecution']['flowLaws'] == [{
        'code': 'stream_state_unverified', 'ownerId': OWNER, 'equationId': None,
        'message': f'Stream feed of volume {OWNER} has no declared exterior state and no donor with a thermodynamic package. '
                   'Its recorded composition and enthalpy were not checked.'}]
    assert 'were not checked' in SteadySystem(prepare_steady_transform(system.model)['model']).flow_notices
