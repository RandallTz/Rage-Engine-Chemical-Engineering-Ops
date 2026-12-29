"""Templates that use later Engine features give the same result fresh, kept in memory and read from the store.

Cold (no store) is the reference: exponential laws with their recorded guards, a deduced reverse rate, the
contact powers of a rotor, and the premise recorded by a partial derivative of state.
"""
import copy
import json

import pytest
import sympy as sp

from core.compilador import template_lowering
from core.compilador.derived import DerivedSystem, LoweringError
from core.mathematics.expression_codec import pack, unpack
from core.mathematics.validity import HoldsForState
from core.modelo import template_store
from core.modelo.equation_workbench import build
from test_compiled_templates import counting, forget, prepare, published, store, text  # noqa: F401 (store is a fixture)


def brake():
    from flowsheet_work_inputs import authored_exponential
    return authored_exponential()


def reverse_rate():
    from test_reverse_rate import equipment_template
    return equipment_template()


@pytest.mark.parametrize('case', [brake, reverse_rate])
def test_an_instance_is_the_same_without_and_with_the_store(case, store, monkeypatch):  # noqa: F811
    folder, counted = store
    source = case()
    template_store.disable()
    forget()
    reference = published(prepare(source))
    template_store.configure(cache=folder, shipped=[])
    forget()
    assert published(prepare(source)) == reference
    assert counted('written') == 4 and counted('unencodable') == 0
    count = counting(monkeypatch)
    forget()
    assert published(prepare(source)) == reference
    assert (count.replays, count.lowerings) == (0, 0)


def test_an_edited_template_is_prepared_anew(store):  # noqa: F811
    """A source edit (F4): stored and kept results of the earlier law never answer for the edited one."""
    from core.compilador.derived import source_signature
    from core.modelo.equation_workbench import edit
    folder, _ = store
    source = brake()
    earlier = published(prepare(source))
    history = source['motores']['equationWorkbench']['operations']
    position, law = next((n, op) for n, op in enumerate(history, 1) if op['kind'] == 'declare_relation' and 'exp(' in op['right'])
    edited = copy.deepcopy(source)
    def record(action):
        edited['motores']['equationWorkbench'] = edit(edited, action)['definition']
        edited['motores']['derivedExecution']['sourceSignature'] = source_signature(edited)
    record({'kind': 'replace', 'position': position, 'reason': 'Twice the viscosity',
            'operation': {**{k: v for k, v in law.items() if k != 'sourceSignatures'}, 'right': '2*(' + law['right'] + ')'}})
    warm = published(prepare(edited))
    assert warm != earlier and 'edits' not in json.loads(warm[0])['model']['motores']['equationWorkbench']
    assert published(prepare(edited)) == warm
    template_store.disable()
    forget()
    assert published(prepare(edited)) == warm
    template_store.configure(cache=folder, shipped=[])
    record({'kind': 'undo_replace'})
    assert published(prepare(edited)) == earlier


def test_a_stale_reverse_rate_is_refused_with_a_filled_store(store):  # noqa: F811
    from core.compilador.flowsheet_network import prepare as network
    from test_reverse_rate import two_reactors
    template = reverse_rate()
    network(two_reactors(template, {}), 'dynamic')
    for clean in (lambda: None, forget):
        clean()
        for data, message in (({'initial1': '10'}, 'initial charge'), ({'forwardRate': '2e-7'}, 'forward rate constant')):
            with pytest.raises(LoweringError, match=message) as caught:
                network(two_reactors(template, data), 'dynamic')
            assert caught.value.diagnostics[0]['code'] == 'stale_reverse_rate'


def test_the_contact_powers_of_a_rotor_survive_the_store(store):  # noqa: F811
    folder, counted = store
    from rotor_clutch_inputs import authored
    source = authored()['model']
    direct = DerivedSystem(copy.deepcopy(source))
    assert direct.contact_powers, 'the case must have something to report'
    for _ in range(2):
        forget()
        plan = template_lowering.compile_template(source)
        assert plan.contact_powers == direct.contact_powers
        assert text(plan.report) == text(direct.report)
        assert plan.rhs(0., plan.initial()).tolist() == direct.rhs(0., direct.initial()).tolist()
    assert counted('unencodable') == 0 and counted('hits') >= 1


def test_a_file_that_cannot_be_lowered_is_ignored(store, monkeypatch):  # noqa: F811
    _, counted = store
    source = brake()
    reference = text(template_lowering.compile_template(source).report)

    def refuse(*args):
        raise LoweringError('unbound_quantity', 'A quantity of the stored file is not bound.')
    monkeypatch.setattr(template_lowering, '_runtime', refuse)
    forget()
    ignored = counted('ignored')
    assert text(template_lowering.compile_template(source).report) == reference
    assert counted('ignored') == ignored + 1


def test_only_plans_with_the_closure_that_can_be_restored_are_stored():
    from types import SimpleNamespace
    from core.compilador.derived_closure import PackageClosure, RigidVapourClosure
    plan = lambda *kinds: SimpleNamespace(closures=[kind.__new__(kind) for kind in kinds])
    assert template_lowering._storable(plan()) and template_lowering._storable(plan(PackageClosure))
    assert not template_lowering._storable(plan(PackageClosure, RigidVapourClosure))


def test_the_premise_of_a_state_derivative_is_stored_exactly():
    x, y = sp.Symbol('x', real=True), sp.Symbol('y', real=True)
    premise = HoldsForState(sp.Eq(x, 2*y, evaluate=False), sp.Tuple(x, y), evaluate=False)
    read = unpack(json.loads(json.dumps(pack(premise))))
    assert type(read) is HoldsForState and sp.srepr(read) == sp.srepr(premise)
