"""Package volumes without a reaction: their recorded stream relations are compared with the package.

The balances hold for any stream law, so each wrong relation below used to be solved without a message.
"""
import copy

import pytest

import derived_closure_inputs as inputs
from core.compilador.derived import DerivedSystem
from core.compilador.derived_graph import LoweringError
from core.compilador.steady import SteadySystem
from core.modelo.steady_transform import prepare_steady_transform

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


def test_a_stream_without_a_package_state_is_published_as_not_checked(monkeypatch):
    from core.compilador.derived_closure import PackageClosure
    model, original = drum(monkeypatch), PackageClosure.__init__

    def without_inlets(self, *arguments):
        original(self, *arguments)
        self.inlets = {}
    monkeypatch.setattr(PackageClosure, '__init__', without_inlets)
    from core.compilador import stream_relations
    from core.compilador.provider_admission import notices

    class Stop(Exception):
        pass
    seen = {}
    check = stream_relations.check_package_streams

    def stop(system):
        check(system)
        seen['notices'] = notices(system)
        raise Stop
    monkeypatch.setattr(stream_relations, 'check_package_streams', stop)
    with pytest.raises(Stop):
        DerivedSystem(model)
    assert [row['code'] for row in seen['notices']] == ['stream_state_unverified'] and 'feed' in seen['notices'][0]['message']
