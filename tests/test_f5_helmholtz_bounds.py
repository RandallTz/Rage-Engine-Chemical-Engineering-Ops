"""Certified enclosures of the Peng-Robinson Helmholtz derivatives (F5): 50-digit containment and refusals.

The reference integrates the pressure equation numerically (tests/rigid_eos_inputs.py) and differentiates that integral,
so it shares no closed form with core/reactions/helmholtz_bounds.py."""
import copy
import random

import mpmath as mp
from mpmath import iv
import numpy as np
import pytest

import equilibrium_reaction_liquid_inputs as L
import rigid_eos_inputs as E
from core.reactions import chemical_equilibrium as ce
from core.reactions import helmholtz_bounds as hb
from core.termodinamica import derived_bridge as bridge
from core.termodinamica.eos_closure import EOSPhase

LIQUID, LIQUID_NU = ['67-56-1', '108-88-3', '64-17-5', '71-43-2'], [-1, -1, 1, 1]   # methanol + toluene = ethanol + benzene
STATES = {'vapor': (L.RIGID, L.RIGID_NU, 520., .03, (.4, 7.4, 2.8, 1.8)), 'liquido': (LIQUID, LIQUID_NU, 350., 5.0e-4, (1.4, 2.4, 1.6, .6))}


def _provider(species, kind, package=E.PACKAGE):
    return EOSPhase(bridge._system(package, species), kind, anchor='gas')


def _box(kind, width):
    _, _, T, V, n = STATES[kind]
    span = lambda v, w: [v * (1 - w), v * (1 + w)]
    return {'T': span(T, width / 4), 'V': span(V, width / 4), 'n': [span(x, width) for x in n]}


BINARY = lambda v: mp.mpf(float(v))     # the bounds take the binary64 data as exact numbers
R = BINARY(8.314462618)


def _molar(cas, T):
    """(h, s at P0) [J/mol, J/(mol K)] of the pure ideal gas with formation reference: Poling cp, Hfg and S0g at 298.15 K."""
    a, T0 = [BINARY(v) for v in L.data.especie(cas).cp], BINARY(298.15)
    h = BINARY(L.rx.Hfg(cas)) + R * mp.fsum(c * (T ** (k + 1) - T0 ** (k + 1)) / (k + 1) for k, c in enumerate(a))
    s = BINARY(L.rx.S0g(cas)) + R * (a[0] * mp.log(T / T0) + mp.fsum(c * (T ** k - T0 ** k) / k for k, c in enumerate(a) if k))
    return h, s


def _reference(species, nu, T, V, n, kij=None):
    """Every published quantity at one point, from the integral of the pressure equation."""
    eos = E.PengRobinson(species, kij, BINARY, R)
    size = range(len(n))

    def partial(function, *orders):
        """Mixed partial derivative; orders maps coordinate index (0: T, 1: V, 2..: n) to its order."""
        point, order = [T, V, *n], dict(orders)
        used = sorted(order)
        def reduced(*values):
            x = list(point)
            for k, v in zip(used, values):
                x[k] = v
            return function(x[0], x[1], x[2:])
        return mp.diff(reduced, tuple(point[k] for k in used), tuple(order[k] for k in used))
    A = eos.residual
    pure = lambda i, j: partial(A, (2 + i, 2)) if i == j else partial(A, (2 + i, 1), (2 + j, 1))
    A_n = [partial(A, (2 + i, 1)) for i in size]
    A_nn = [[None] * len(n) for _ in size]
    for i in size:
        for j in range(i, len(n)):
            A_nn[i][j] = A_nn[j][i] = pure(i, j)
    full = [[A_nn[i][j] + (R * T / n[i] if i == j else 0) for j in size] for i in size]
    A_nT = [partial(A, (0, 1), (2 + i, 1)) for i in size]
    A_TT = partial(A, (0, 2))
    def ideal(i, t):
        h, s = _molar(species[i], t)
        return h - t * s + R * t * mp.log(n[i] * R * t / (V * 100000))
    mu = [ideal(i, T) + A_n[i] for i in size]
    slope = [mp.diff(lambda t: ideal(i, t), T) + A_nT[i] for i in size]
    affinity = mp.fsum(c * m for c, m in zip(nu, mu)) / (R * T)
    capacity = mp.fsum(x * (mp.diff(lambda t: _molar(c, t)[0], T) - R) for x, c in zip(n, species)) - T * A_TT
    return {'A_res': A(T, V, n), 'A_res_n': A_n, 'A_res_nn': A_nn, 'A_res_nT': A_nT, 'A_res_TT': A_TT, 'A_nn': full,
            'P': eos.pressure(T, V, n), 'dP_dV': mp.diff(lambda v: eos.pressure(T, v, n), V), 'Cv': capacity, 'g': [affinity],
            'dg_dn': [[mp.fsum(c * full[i][k] for i, c in enumerate(nu)) / (R * T) for k in size]],
            'dg_dT': [mp.fsum(c * s for c, s in zip(nu, slope)) / (R * T) - affinity / T]}


def _contained(bounds, values):
    for name, value in values.items():
        interval, exact = np.asarray(bounds[name]), np.asarray(value, dtype=object)
        for index in np.ndindex(exact.shape):
            lo, hi = interval[index]
            assert mp.mpf(float(lo)) <= exact[index] <= mp.mpf(float(hi)), (name, index)


@pytest.mark.parametrize('kind', STATES)
@pytest.mark.parametrize('width', [0, 1e-3])
def test_enclosures_contain_50_digit_values_at_random_points(kind, width):
    species, nu = STATES[kind][:2]
    box = _box(kind, width)
    result = hb.helmholtz_bounds(_provider(species, kind), [nu], box, phase_id=kind)
    assert result['certified'], result['diagnostics']
    if width == 0:   # sharp at a point: a few units in the last place, so containment is not obtained by wide bounds
        for name in ('P', 'Cv', 'dP_dV'):
            lo, hi = result['bounds'][name]
            assert 0 < hi - lo <= 1e-14 * abs(lo)
    draw = random.Random(20261229)
    with mp.workdps(50):
        for _ in range(1 if width == 0 else 2):
            point = lambda p: mp.mpf(p[0]) + (mp.mpf(p[1]) - mp.mpf(p[0])) * mp.mpf(draw.random())
            values = _reference(species, nu, point(box['T']), point(box['V']), [point(p) for p in box['n']])
            _contained(result['bounds'], values)


def test_nonzero_interaction_parameters_are_enclosed():
    """The published package has k_ij = 0; the forms of the mixing rule are checked for any k_ij."""
    species, nu, T, V, n = STATES['vapor']
    provider = _provider(species, 'vapor')
    kij = [[0, .1, -.05, .02], [.1, 0, .07, .01], [-.05, .07, 0, 0], [.02, .01, 0, 0]]
    provider.sistema = copy.copy(provider.sistema); provider.sistema.full = copy.copy(provider.sistema.full)
    provider.sistema.full.kij = np.array(kij)
    box = {'T': [T, T], 'V': [V, V], 'n': [[x, x] for x in n]}
    result = hb.helmholtz_bounds(provider, [nu], box, phase_id='vapor')
    with mp.workdps(50):
        _contained(result['bounds'], _reference(species, nu, mp.mpf(T), mp.mpf(V), [mp.mpf(x) for x in n], [[mp.mpf(float(v)) for v in row] for row in kij]))
    assert result['certified']


@pytest.mark.parametrize('kind', STATES)
def test_point_state_agrees_with_its_enclosure_and_with_the_package(kind):
    species, nu, T, V, n = STATES[kind]
    provider = _provider(species, kind)
    state = hb.state_at_volume(provider, [nu], T, V, n)
    bounds = hb.helmholtz_bounds(provider, [nu], _box(kind, 0), phase_id=kind)['bounds']
    for name, value in (('P', state['P']), ('Cv', state['Cv']), ('dg_dT', state['dg_dT'][0]), ('g', state['affinity_RT'][0])):
        lo, hi = np.asarray(bounds[name]).reshape(-1, 2)[0]
        assert abs(value - (lo + hi) / 2) <= 1e-11 * max(1, abs(lo))
    assert np.max(np.abs(np.asarray(state['dg_dn'])[0] - np.mean(bounds['dg_dn'][0], axis=1))) < 1e-10
    assert np.max(np.abs(np.asarray(state['mu']) - provider.mu(T, state['P'], np.array(n)))) < 1e-7   # the (T, P) route through the volume root


def test_a_box_from_liquid_to_vapour_is_rejected_and_not_sampled():
    species, nu, T, V, n = STATES['liquido']
    provider = _provider(species, 'liquido')
    wide = {'T': [340, 360], 'V': [V, .03], 'n': [[x, x] for x in n]}
    ends = [hb.helmholtz_bounds(provider, [nu], {**wide, 'V': [v, v]}, phase_id='liquido')['certified'] for v in (V, .03 * 8)]
    result = hb.helmholtz_bounds(provider, [nu], wide, phase_id='liquido')
    assert ends == [True, True]                      # both ends are stable; the states between them are not
    assert not result['certified'] and result['proof'] is None and result['diagnostics']


def test_a_spinodal_state_is_refuted():
    species, nu, T, _, n = STATES['liquido']
    provider = _provider(species, 'liquido')
    V = 1.2e-3
    with mp.workdps(30):
        assert mp.diff(lambda v: E.PengRobinson(species).pressure(mp.mpf(T), v, list(map(mp.mpf, n))), mp.mpf(V)) > 0
    result = hb.helmholtz_bounds(provider, [nu], {'T': [T, T], 'V': [V, V], 'n': [[x, x] for x in n]}, phase_id='liquido')
    assert not result['certified'] and result['refuted']
    assert {'MECHANICAL_STABILITY_NOT_PROVED', 'PHASE_STABILITY_NOT_PROVED'} == {row['code'] for row in result['diagnostics']}


def test_the_gershgorin_radius_is_rounded_outward():
    """[[1 + 2^-60, 1 + 2^-56], [same, 1 + 2^-60]] is indefinite and lies in the box; a radius summed in 53 bits is 1 and hides it."""
    with hb._jb._PRECISION_LOCK:
        old, iv.prec = iv.prec, 113
        try:
            diagonal, half = iv.mpf(1) + iv.mpf(2) ** -60, iv.mpf(1) + iv.mpf(2) ** -56
            wide = half * iv.mpf([-1, 1])
            assert hb.positive_definite([[diagonal, wide], [wide, diagonal]]) is False
            assert hb.positive_definite([[diagonal, wide / 2], [wide / 2, diagonal]]) is True
        finally:
            iv.prec = old


def test_a_reaction_row_without_coefficients_is_a_located_error():
    species, nu, T, V, n = STATES['vapor']
    point = {'T': [T, T], 'V': [V, V], 'n': [[x, x] for x in n]}
    with pytest.raises(ce.ChemicalEquilibriumError) as error:
        hb.helmholtz_bounds(_provider(species, 'vapor'), [nu, [0] * len(nu)], point, phase_id='vapor')
    assert error.value.code == 'NU_ZERO_ROW' and error.value.detail['path'] == 'nu[1]'


def test_domain_and_provider_refusals():
    species, nu, T, V, n = STATES['liquido']
    provider = _provider(species, 'liquido')
    point = {'T': [T, T], 'V': [V, V], 'n': [[x, x] for x in n]}
    code = lambda p, box, rows=(nu,): (lambda r: (r['certified'], r['refuted'], r['diagnostics'][0]['code']))(hb.helmholtz_bounds(p, rows, box, phase_id=p.tipo))
    assert code(provider, {**point, 'V': [1e-4, 1e-4]}) == (False, True, 'ENCLOSURE_DOMAIN')      # below the co-volume
    assert code(provider, {**point, 'V': [1e-4, V]})[0] is False
    assert code(provider, {**point, 'T': [T, 1500]}) == (False, True, 'OUT_OF_DOMAIN')
    assert code(_provider(species, 'liquido', 'psrk-unifac'), point) == (False, True, 'PROVIDER_UNSUPPORTED')
    with pytest.raises(ce.ChemicalEquilibriumError):
        hb.helmholtz_bounds(provider, [nu], {'T': [T, T], 'P': [1e5, 1e5], 'n': point['n']}, phase_id='liquido')
    with pytest.raises(ce.ChemicalEquilibriumError):
        hb.helmholtz_bounds(provider, [nu], point, phase_id='vapor')


def test_the_ideal_gas_bounds_refuse_an_equation_of_state_phase():
    """EOSPhase is a PackagePhase: enclosing its vapour as an ideal gas would be a wrong certificate."""
    species, nu, T, _, n = STATES['vapor']
    box = {'T': [T, T], 'P': [1e5, 1e5], 'n': [[x, x] for x in n]}
    provider = _provider(species, 'vapor')
    for call in (lambda: ce.reaction_jacobian_bounds(provider, [nu], box, phase_id='vapor', standard_state='ideal_gas_P0'),
                 lambda: ce.heat_capacity_bounds(provider, box, phase_id='vapor', standard_state='ideal_gas_P0')):
        with pytest.raises(ce.ChemicalEquilibriumError) as error:
            call()
        assert error.value.code == 'PROVIDER_UNSUPPORTED'


def test_definiteness_test_matches_the_eigenvalues():
    draw = np.random.default_rng(7)
    point = lambda M: [[hb._I(float(v)) for v in row] for row in M]
    for _ in range(40):
        A = draw.normal(size=(4, 4)); M = A @ A.T + draw.uniform(-2, 1) * np.eye(4); M = (M + M.T) / 2
        least = np.linalg.eigvalsh(M)[0]
        if abs(least) > 1e-6:
            assert hb._with_precision(lambda: hb.positive_definite(point(M))) == (least > 0)
