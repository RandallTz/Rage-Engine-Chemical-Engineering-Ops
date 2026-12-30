"""The mixer and the splitter against balances written here, with core.mezclas called directly (no bridge, no graph, no template).

Steady: the mixed stream and its temperature follow from three streams and one energy balance, without the model.
Dynamic: a second integration of the same physics, written separately, with another method.
"""
import math
from pathlib import Path
import sys

import numpy as np
import pytest
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

import mixing_inputs as inputs  # noqa: E402
from core import mezclas  # noqa: E402
from core.compilador.derived_graph import LoweringError  # noqa: E402
from core.compilador.flowsheet_network import resolve, selection_for  # noqa: E402
from derived_closure_inputs import PACKAGE_ID  # noqa: E402
from tools.templates.publish import plant  # noqa: E402
from tools.templates.units import UNITS  # noqa: E402

CAS = {'process': ('64-17-5', '7732-18-5'), 'small': ('64-17-5', '64-19-7', '141-78-6', '7732-18-5')}
UNIT = {'process': '{}-ethanol-water-process', 'small': '{}-esterification'}
CASES = [('mixer', 'process'), ('mixer', 'small'), ('splitter', 'process'), ('splitter', 'small')]


@pytest.fixture(scope='module')
def models():
    made = {}
    def get(kind, size):
        if (kind, size) not in made:
            made[kind, size] = UNITS[UNIT[size].format(kind)]['build']()
        return made[kind, size]
    return get


def run(model, mode, data=None, compositions=None, horizon=None):
    value = {'model': model, 'ports': model['template']['ports']}
    unit = {'id': 'U1', 'template': 'unit', 'data': {k: {'texto': repr(v), 'unidad': model['datos'][k]['declaracion']['unidad']} for k, v in (data or {}).items()}}
    sheet = plant(value, [{**unit, **({'compositions': compositions} if compositions else {})}])
    if horizon:
        sheet['datos']['study.tf']['declaracion']['texto'] = repr(horizon)
    result = resolve(sheet, selection_for(sheet, mode))
    assert result['estado'] == 'resuelto', result['procedencia'].get('mensaje')
    return result


def number(model, key):
    return float(model['datos'][key]['declaracion']['texto'])


class Liquid:
    """A liquid of the package, by mass: ideal mixing plus the excess enthalpy of its activity coefficients (Gibbs-Helmholtz)."""
    def __init__(self, size):
        self.s = mezclas.Sistema(PACKAGE_ID, list(CAS[size]), solo_liquido=True)
        self.M = np.asarray(self.s.M, float)

    def flow(self, rate, moles):
        z = np.asarray(moles, float)
        return rate * z * self.M / float(z @ self.M)

    def H(self, masses, T, P):
        n = np.asarray(masses, float) / self.M
        idx = [i for i in range(len(n)) if n[i] > 0]
        x, step = n[idx] / n.sum(), .05
        gamma = lambda at: float(x @ np.asarray(self.s._lngamma(at, x, idx)))       # G excess / RT at constant composition
        slope = (8 * (gamma(T + step) - gamma(T - step)) - (gamma(T + 2 * step) - gamma(T - 2 * step))) / (12 * step)
        return math.fsum(n[i] * self.s.esp[i].h_L(T, P) for i in idx) - n.sum() * 8.31446261815324 * T * T * slope

    def at(self, masses, H, P):
        T = brentq(lambda at: self.H(masses, at, P) - H, 290., 372., xtol=1e-10)
        return T, float(np.asarray(masses) / self.M @ np.asarray(self.s.vL))


def feeds(model, liquid, data, compositions):
    """The component flows and the enthalpy flow of each inlet."""
    out = []
    for number_, port in enumerate(p['id'] for p in model['template']['ports'] if p['id'].startswith('feed')):
        end = '' if number_ == 0 else str(number_ + 1)
        value = lambda key: data.get(key, number(model, key))
        stream = next(s for s in model['corrientes'] if s['id'] == port)
        moles = [(compositions or {}).get(port, stream['estadoExterior']['composicion']['fracciones'])[str(i + 1)] for i in range(len(liquid.M))]
        rate = value('solve.F' + end)
        masses = liquid.flow(rate, moles)
        out.append((masses, liquid.H(masses, value(f'feed{end}.T'), value(f'feed{end}.P')) if rate else 0.))
    return out


def streams(result):
    return {row['id']: row for row in result['procedencia']['networkStreams']['rows']}


def parts(row):
    return np.array([c['massFlow'] for c in row['components']])


MIXES = {'defaults': ({}, None),
         'two inlets': ({'solve.F3': 0.}, None),
         'hot and cold': ({'feed.T': 300., 'feed2.T': 345., 'feed3.T': 310.}, None),
         'pure feeds': ({}, 'pure')}


@pytest.mark.parametrize('case', MIXES)
@pytest.mark.parametrize('size', ['process', 'small'])
def test_the_mixed_stream_is_the_sum_of_its_inlets_at_the_temperature_of_their_enthalpy(models, size, case):
    data, special = MIXES[case]
    model, liquid = models('mixer', size), Liquid(size)
    compositions = None
    if special:     # each inlet almost or entirely one substance (half ester and half water would be two liquids, which is refused)
        n = len(liquid.M)
        pure = lambda k: {str(i + 1): float(i == k) for i in range(n)}
        # The unit starts from its own initial masses, far from this mixture; the plant calculation gives the start itself.
        data = dict(zip(('drum.mass', 'drum.mass2', 'drum.mass3', 'drum.mass4'), (.5, .5, .3, .02) if n == 4 else (150., 90.)))
        compositions = {'feed': pure(0), 'feed2': pure(1), 'feed3': pure(0) if n == 2 else {'1': 0., '2': 0., '3': .95, '4': .05}}
    result = run(model, 'steady', data, compositions)
    entering = feeds(model, liquid, data, compositions)
    total, H = sum(m for m, _ in entering), math.fsum(h for _, h in entering)
    P = number(model, 'drum.pressure')
    out = streams(result)['U1-liquid']
    assert parts(out) == pytest.approx(total, rel=1e-9)
    assert out['temperature'] == pytest.approx(liquid.at(total, H, P)[0], abs=1e-6)
    # The temperature lies near those of the inlets; pure substances cool by about 8 K more when they mix (excess enthalpy of 1.1 kJ/mol).
    near = 10 if special else 3
    temperatures = [data.get(k, number(model, k)) for k, (m, _) in zip(('feed.T', 'feed2.T', 'feed3.T'), entering) if m.sum()]
    assert min(temperatures) - near < out['temperature'] < max(temperatures) + near


@pytest.mark.parametrize('fraction', [.02, .3, .8])
@pytest.mark.parametrize('size', ['process', 'small'])
def test_the_split_is_exact_and_keeps_composition_temperature_and_enthalpy(models, size, fraction):
    model, liquid = models('splitter', size), Liquid(size)
    out = streams(run(model, 'steady', {'solve.split': fraction}))
    (feed, H), = feeds(model, liquid, {}, None)
    assert parts(out['U1-second']) == pytest.approx(fraction * feed, rel=1e-9)
    assert parts(out['U1-liquid']) == pytest.approx((1 - fraction) * feed, rel=1e-9)
    assert out['U1-second']['specificEnthalpy'] == pytest.approx(out['U1-liquid']['specificEnthalpy'], rel=1e-12)
    T = liquid.at(feed, H, number(model, 'drum.pressure'))[0]
    assert out['U1-second']['temperature'] == pytest.approx(T, abs=1e-6) and out['U1-liquid']['temperature'] == pytest.approx(T, abs=1e-6)


def reference(kind, model, liquid, times):
    """Masses, enthalpy and outlet flows of the vessel by a separate integration of its balances."""
    entering = feeds(model, liquid, {}, None)
    inflow, heat = sum(m for m, _ in entering), math.fsum(h for _, h in entering)
    n, value = len(liquid.M), lambda key: number(model, key)
    P, g, A = value('drum.pressure'), value('solve.g'), value('solve.A')
    split = kind == 'splitter'

    def rates(t, y):
        m, H, F = y[:n], y[n], y[n + 1:]
        _, volume = liquid.at(m, H, P)
        mass, out = m.sum(), F.sum()
        rho = mass / volume
        floor = P + mass * g / A
        area = value('solve.pipeArea')
        first = area / value('solve.length') * (floor - value('solve.Pout') - value('solve.K') * F[0] * abs(F[0]) / (2 * rho * area ** 2))
        share = value('solve.split') if split else 0.
        second = [(share / (1 - share) * F[0] - F[1]) / value('solve.tau')] if split else []
        return [*(inflow - out * m / mass), heat - out * H / mass, first, *second]
    m0 = np.array([value('drum.mass' + ('' if i == 0 else str(i + 1))) for i in range(n)])
    y0 = [*m0, liquid.H(m0, value('drum.temperature'), P), value('solve.F0'), *([value('solve.F02')] if split else [])]
    size = np.array([*[m0.max()] * n, abs(y0[n]) + 1., *y0[n + 1:]])
    found = solve_ivp(rates, (0, times[-1]), y0, method='LSODA', rtol=1e-9, atol=1e-10 * size, t_eval=times)
    assert found.success
    return found.y


@pytest.mark.parametrize('kind, size', CASES)
def test_the_transient_agrees_with_a_separate_integration(models, kind, size):
    model, liquid = models(kind, size), Liquid(size)
    result = run(model, 'dynamic', horizon=3000. if size == 'process' else 4000.)
    times = np.asarray(result['ejes'][0]['valores'], float)
    y, n = reference(kind, model, liquid, times), len(liquid.M)
    rows = {row['nombre']: np.asarray(row['valores'], float) for row in result['series'] if isinstance(row['valores'], list)}
    pick = lambda start, end: next(v for k, v in rows.items() if k.startswith(start) and k.endswith(end))
    for i in range(n):
        assert pick('m__', f'__{i + 1}(t)') == pytest.approx(y[i], rel=2e-6)
    assert rows['liquidMassFlow(t)'] == pytest.approx(y[n + 1], rel=2e-5)
    temperature = [liquid.at(row[:n], row[n], number(model, 'drum.pressure'))[0] for row in y.T]
    assert pick('T__', '(t)') == pytest.approx(temperature, abs=2e-4)
    if kind == 'splitter':
        assert rows['secondMassFlow(t)'] == pytest.approx(y[n + 2], rel=2e-5)
    assert max(abs(y[n + 1] - y[n + 1][-1])) > 1e-3 * y[n + 1][-1]      # something happens in this run


def test_a_split_that_the_valve_cannot_make_is_refused(models):
    """The valve only takes pressure away: a higher pressure at the second outlet has no solution."""
    with pytest.raises(LoweringError, match='valveDrop'):
        run(models('splitter', 'process'), 'steady', {'solve.Pout2': 1.2e5})


def test_every_equation_comes_from_the_recorded_operations(models):
    """No relation of the mixer or the splitter repeats a balance: they are definitions, constitutive relations and constraints."""
    for kind in ('mixer', 'splitter'):
        workbench = models(kind, 'small')['motores']['equationWorkbench']
        kinds = {row.get('relationKind') for row in workbench['operations'] if row['kind'] == 'declare_relation'}
        assert kinds <= {'definition', 'constitutive', 'constraint'}, kinds
        balances = [row for row in workbench['operations'] if row['kind'] == 'declare_relation' and 'Derivative' in str(row.get('left')) + str(row.get('right'))]
        assert not balances
