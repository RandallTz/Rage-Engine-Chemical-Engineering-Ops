"""F5 item 4: rigid (constant U and V), thermally coupled equilibrium region of a package vapour.

The recorded energy balance of a closed, adiabatic, rigid region is dU/dt = 0 (dU/dt = Q with a heater). The region's
package closure returns T from U = sum n_i u_i(T) and P = n R T / V, so the coordinates of the extent block are U, V and
the conserved amounts, and the certificate encloses
    dg/dxi|_{U,V} = (dg/dn|_{T,V}) N + R T^2 (dg/dT|_V)(dg/dT|_V)^T / C_v.

Case: water + toluene + 2 methanol = 3 acetone with excess toluene (sum nu = -1, exothermic), 4 m3, feed at 370 K.
References are independent of the engine (tests/equilibrium_reaction_liquid_inputs.py): 50-digit mpmath ideal gas
(Poling cp, `chemicals` Hfg and S0g) and, below, a SciPy integration of an invented reversible rate at constant U and V.
"""
import copy
from types import SimpleNamespace
import json
from pathlib import Path

import mpmath as mp
import numpy as np
import pytest
import sympy as sp
from scipy.integrate import solve_ivp

from core import mezclas
from core.compilador.derived import DerivedSystem, resolve_system
from core.compilador.derived_graph import LoweringError, source_signature
from core.compilador.reaction_block import ReactionBlock
from core.compilador.reaction_extent import certify_extent
from core.reactions import chemical_equilibrium as ce
from core.resultados.formato import ErrorResultados, leer_resultados
from core.termodinamica import derived_bridge as bridge
import equilibrium_reaction_liquid_inputs as L

N0, NU, V, FEED_T = L.RIGID_REFERENCE, L.RIGID_NU, L.RIGID_VOLUME, L.RIGID_FEED_T
HEAT, HORIZON = 20000., 1.                       # W, s
T_BOX, XI_BOX = (380, 420), (.6, .75)
ELEMENTS = np.array([[0, 7, 1, 3], [2, 8, 4, 6], [1, 0, 1, 1]])   # C, H, O of water, toluene, methanol, acetone
PATH = 'motores.derivedExecution.feedTemperatures.gas'
U0 = float(L.gas_internal_energy(L.RIGID, N0, FEED_T))


def _series(result, name):
    return next(s['valores'] for s in result['series'] if s['nombre'] == name)


def _author(**options):
    return L.thermal_author('gas', L.RIGID, NU, N0, 'unifac-original', 'vapor', 'gas', 2e4, U0, T_BOX, XI_BOX, .7,
                            rigid=True, rigid_volume=V, **options)


@pytest.fixture(scope='module')
def rigid():
    """Authored once; initialized by the feed temperature alone."""
    datum = _author()
    model = L.feed_temperature(copy.deepcopy(datum), 'gas', FEED_T, (-4e6, 4e6))
    system = DerivedSystem(copy.deepcopy(model))
    xi, T, P = L.coupled_rigid_reference(L.RIGID, NU, N0, U0, V)
    return {'datum': datum, 'model': model, 'system': system, 'result': resolve_system(system), 'xi': xi, 'T': T, 'P': P}


@pytest.fixture(scope='module')
def heated():
    model = _author(heat=HEAT, energy_width=HEAT * HORIZON + 1, final_time=HORIZON, samples=5)
    return resolve_system(DerivedSystem(model))


@pytest.fixture(scope='module')
def deduced(rigid):
    """The same Model with P = n R T/V deduced from the package Gibbs energy by recorded operations."""
    model, ids = L.deduce_vapour_pressure(rigid['model'], 'gas')
    system = DerivedSystem(copy.deepcopy(model))
    return {'model': model, 'ids': ids, 'system': system, 'result': resolve_system(system)}


# --- independent references -------------------------------------------------------------------------------
def test_rigid_run_from_the_feed_temperature_matches_the_50_digit_root(rigid):
    result = rigid['result']
    assert result['estado'] == 'resuelto' and 'initialEnergy' not in rigid['model']['datos']
    assert all(abs(v - U0) <= 1e-12 * abs(U0) for v in _series(result, 'U__gas(t)'))
    assert all(abs(v - float(rigid['xi'])) < 1e-12 for v in _series(result, 'extent(t)'))
    assert all(abs(v - float(rigid['T'])) < 1e-9 for v in _series(result, 'T__gas(t)'))
    assert all(abs(v - float(rigid['P'])) < 1e-7 for v in _series(result, 'P__gas(t)'))
    # The isobaric region with the same feed is another state: the pressure work is not dropped.
    H0 = float(L.gas_enthalpy(L.RIGID, N0, FEED_T))
    feed_P = float(sum(N0) * L.R * FEED_T / V)
    _, isobaric = L.coupled_gas_reference(L.RIGID, NU, N0, H0, feed_P, (.68, 398))
    assert abs(float(isobaric) - float(rigid['T'])) > .5   # 0.68 K, against an agreement of 1e-9 K above


def test_energy_elements_and_state_equation_hold_for_the_published_state(rigid):
    result = rigid['result']
    n = np.array([_series(result, f'n_{i}__gas(t)') for i in range(1, 5)])
    T, P = _series(result, 'T__gas(t)')[-1], _series(result, 'P__gas(t)')[-1]
    assert np.max(np.abs(ELEMENTS @ n - (ELEMENTS @ np.array(N0))[:, None])) < 1e-12
    assert abs(float(L.gas_internal_energy(L.RIGID, n[:, -1], T)) - U0) <= 1e-11 * abs(U0)
    assert abs(P * V - n[:, -1].sum() * float(L.R) * T) <= 1e-13 * P * V


class _Kinetics:
    """r = k (1 - exp(g)) at constant V with dU/dt = Q, in binary64 from the published coefficients only."""

    def __init__(self):
        self.a = np.array([[float(v) for v in L._poling(c)] for c in L.RIGID])
        self.h0 = np.array([float(L.gas_enthalpy_molar(c, L.T0)) for c in L.RIGID])
        self.g0 = np.array([float(L.gas_potential(c, L.T0, L.P0, mp.mpf(1))) for c in L.RIGID])
        self.R, self.nu, self.k = float(L.R), np.array(NU, float), np.arange(self.a.shape[1])

    def cp(self, T):
        return self.R * self.a @ T ** self.k

    def h(self, T):
        T0 = float(L.T0)
        return self.h0 + self.R * self.a @ ((T ** (self.k + 1) - T0 ** (self.k + 1)) / (self.k + 1))

    def affinity(self, xi, T):
        T0, n = float(L.T0), np.array(N0) + self.nu * xi
        s0 = (self.h0 - self.g0) / T0
        s = s0 + self.R * (self.a[:, 0] * np.log(T / T0) + self.a[:, 1:] @ ((T ** self.k[1:] - T0 ** self.k[1:]) / self.k[1:]))
        return self.nu @ (self.h(T) - T * s + self.R * T * np.log(n * self.R * T / (V * float(L.P0)))) / (self.R * T)

    def integrate(self, rate, heat, times):
        def rhs(t, y):
            xi, T = y
            r = rate * (1 - np.exp(self.affinity(xi, T)))
            n = np.array(N0) + self.nu * xi
            return [r, (heat - r * (self.nu @ (self.h(T) - self.R * T))) / (n @ (self.cp(T) - self.R))]
        out = solve_ivp(rhs, (0, times[-1]), [1e-9, FEED_T], method='Radau', rtol=1e-10, atol=1e-12, t_eval=times)
        assert out.success
        return out.y


def test_independent_dynamic_integration_relaxes_to_the_rigid_state(rigid):
    """A reversible rate from the unreacted feed: its long-time limit is the engine's equilibrated state."""
    xi, T = _Kinetics().integrate(1., 0., [0, 40.])[:, -1]
    assert abs(xi - _series(rigid['result'], 'extent(t)')[-1]) < 1e-8
    assert abs(T - _series(rigid['result'], 'T__gas(t)')[-1]) < 1e-6


def test_heated_rigid_region_follows_the_equilibrium_path(heated):
    """dU/dt = Q: every sample is the independent root at U0 + Q t, and the fast-rate integration tends to it."""
    times, U = heated['ejes'][0]['valores'], _series(heated, 'U__gas(t)')
    xi, T = _series(heated, 'extent(t)'), _series(heated, 'T__gas(t)')
    for i, t in enumerate(times):
        assert abs(U[i] - (U0 + HEAT * t)) < 1e-6
        reference = L.coupled_rigid_reference(L.RIGID, NU, N0, U[i], V)
        assert abs(xi[i] - float(reference[0])) < 1e-11 and abs(T[i] - float(reference[1])) < 1e-8
    assert T[-1] - T[0] > 5
    # The lag of the kinetic model is of order (dxi/dt)/k, so it falls tenfold when k grows tenfold.
    lag = [abs(_Kinetics().integrate(k, HEAT, [0, times[-1]])[1, -1] - T[-1]) for k in (1e3, 1e4)]
    assert lag[1] < 1e-3 and lag[0] / lag[1] == pytest.approx(10, rel=.1)


def test_runtime_and_certified_jacobian_against_independent_derivative(rigid):
    """dg/dxi at fixed U and V: runtime value = derivative of the 50-digit constant-U,V affinity, inside the certificate;
    neither the isothermal nor the isobaric (H, P) slope is that number."""
    system = rigid['system']; block = system.algebraic_block
    state = list(system.initial_state[:len(system.states)])
    low, high = block.extent_proof['jacobianBounds'][0][0]
    for xi in (.61, float(rigid['xi']), .74):
        runtime = float(block._jacobian(0., *state, xi)[0][0])
        independent = float(mp.diff(lambda x: L.rigid_affinity(L.RIGID, NU, N0, U0, V, x), mp.mpf(xi), h=mp.mpf('1e-12')))
        assert abs(runtime - independent) <= 1e-9 * independent
        assert 0 < low <= runtime <= high
        n, T, _ = L.rigid_state(L.RIGID, NU, N0, U0, V, xi)
        isothermal = float(sum(v * v / a for v, a in zip(NU, n)))
        slope = sum(v * L.gas_enthalpy_molar(c, T) for c, v in zip(L.RIGID, NU))
        capacity = mp.diff(lambda t: L.gas_internal_energy(L.RIGID, n, t), T, h=mp.mpf('1e-10')) + mp.fsum(n) * L.R
        isobaric = isothermal - float(1 / mp.fsum(n)) + float(slope ** 2 / (L.R * T * T * capacity))
        assert independent - isothermal > .1 and abs(independent - isobaric) > .004   # 1e5 times the agreement above


# --- certificate ------------------------------------------------------------------------------------------
def _provider(species=L.RIGID):
    return ce.PackagePhase(mezclas.Sistema('unifac-original-public', species), 'vapor', anchor='gas')


def _certify(nu, reference, extents, temperature=T_BOX, volume=V, species=L.RIGID):
    return certify_extent(_provider(species), nu, [[v, v] for v in reference], extents, list(temperature), None, phase_id='vapor',
                          standard_state='ideal_gas_P0', thermal=True, volume=[volume, volume])


def _independent_jacobian(species, nu, n, T, volume):
    """Jacobian of g(xi) at fixed U and V by implicit differentiation, with 50-digit differences of mu and U."""
    mp.mp.dps = 50
    n, T, h = [mp.mpf(v) for v in n], mp.mpf(T), mp.mpf('1e-15')
    def g(shift, t):
        m = [a + sum(x * row[i] for x, row in zip(shift, nu)) for i, a in enumerate(n)]
        P = mp.fsum(m) * L.R * t / volume
        return ([mp.fsum(v * L.gas_potential(c, t, P, a / mp.fsum(m)) for c, v, a in zip(species, row, m) if v) / (L.R * t) for row in nu],
                L.gas_internal_energy(species, m, t))
    axes = [[h * (i == j) for i in range(len(nu))] for j in range(len(nu))]
    zero = [0] * len(nu)
    central = lambda up, down: ([(a - b) / (2 * h) for a, b in zip(up[0], down[0])], (up[1] - down[1]) / (2 * h))
    gT, UT = central(g(zero, T + h), g(zero, T - h))
    columns = [central(g(e, T), g([-v for v in e], T)) for e in axes]
    return [[float(column[0][a] - gT[a] * column[1] / UT) for column in columns] for a in range(len(nu))]


@pytest.mark.parametrize('species, nu, reference, extents, volume', [
    (L.RIGID, [NU], N0, [[.5, .8]], V),
    # sum nu = +1 with an inert species: ethyl acetate + ethanol = water + 2 acetone
    (['141-78-6', '64-17-5', '7732-18-5', '67-64-1', '108-88-3'], [[-1, -1, 1, 2, 0]], (1, 1, 0, 0, 2), [[.3, .8]], .5),
    # two extents, sum nu = -1 and 0: the rigid case and 2 ethanol = 1-butanol + water
    ([*L.RIGID, '64-17-5', '71-36-3'], [[*NU, 0, 0], [1, 0, 0, 0, -2, 1]], (1, 8, 4, 0, 2, 0), [[.4, .5], [.4, .5]], V)])
def test_certificate_encloses_the_independent_jacobian_over_the_box(species, nu, reference, extents, volume):
    proof = _certify(nu, reference, extents, volume=volume, species=species)
    assert proof['certified'] and proof['heatCapacityBounds'][0] > 0 and proof['determinantBounds'][0] > 0
    rng = np.random.default_rng(4)
    for draw in [np.zeros(len(nu) + 1), np.ones(len(nu) + 1), *rng.random((4, len(nu) + 1))]:
        xi = [lo + d * (hi - lo) for d, (lo, hi) in zip(draw, extents)]
        T = T_BOX[0] + draw[-1] * (T_BOX[1] - T_BOX[0])
        n = [a + sum(x * row[i] for x, row in zip(xi, nu)) for i, a in enumerate(reference)]
        P = sum(n) * float(L.R) * T / volume
        assert proof['pressureBox'][0] <= P <= proof['pressureBox'][1]
        J = np.array(_independent_jacobian(species, nu, n, T, volume))
        for a, row in enumerate(proof['jacobianBounds']):
            for b, (low, high) in enumerate(row):
                assert low - 1e-12 * abs(low) <= J[a, b] <= high + 1e-12 * abs(high)
        assert proof['determinantBounds'][0] <= np.linalg.det(J) * (1 + 1e-12)


@pytest.mark.parametrize('extents, temperature, volume, code, path', [
    ([[0., .7]], T_BOX, V, 'reaction_amount_not_positive', 'equilibriumReactions.extents'),       # no acetone at xi = 0
    ([[.6, 1.]], T_BOX, V, 'reaction_amount_not_positive', 'equilibriumReactions.extents'),       # no water at xi = 1
    ([[.6, .75]], (380, 480), V, 'OUT_OF_DOMAIN', 'equilibriumReactions.box.T'),
    ([[.6, .75]], T_BOX, .05, 'OUT_OF_DOMAIN', 'equilibriumReactions.box.P')])                    # about 0.8 MPa
def test_certificate_fails_where_the_potentials_are_not_defined(extents, temperature, volume, code, path):
    with pytest.raises(LoweringError) as caught:
        _certify([NU], N0, extents, temperature, volume)
    row = caught.value.diagnostics[0]
    assert (row['code'], row['path']) == (code, path)


def test_unproved_heat_capacity_exhausts_the_subdivision_and_is_rejected(monkeypatch):
    """C_p bounds that do not exceed n R leave C_v unproved: the certificate fails instead of assuming it."""
    honest = ce.heat_capacity_bounds

    def weak(*args, **kwargs):
        out = honest(*args, **kwargs)
        return {**out, 'bounds': {'Cp': [1., out['bounds']['Cp'][1]]}}
    monkeypatch.setattr(ce, 'heat_capacity_bounds', weak)
    for extents, temperature in (([[.7, .7]], (400, 400)), ([[.6, .75]], T_BOX)):   # a point box, and a box that splits to the depth limit
        with pytest.raises(LoweringError) as caught:
            _certify([NU], N0, extents, temperature)
        row = caught.value.diagnostics[0]
        assert row['code'] == 'reaction_index_not_certified' and 'C_v' in row['message'] and row['path'] == 'equilibriumReactions.heatCapacity'
    assert 'depth limit 20' in row['message']


def test_heat_capacity_not_proved_on_the_whole_box_is_proved_after_splitting():
    """3 acetone = water + toluene + 2 methanol over a wide box: C_v > 0 only follows after subdivision."""
    species = ['67-64-1', '7732-18-5', '108-88-3', '67-56-1']; nu, n0, box, volume = [-3, 1, 1, 2], (3, 0, 0, 0), (.05, .95), 1.
    proof = _certify([nu], n0, [list(box)], (330, 450), volume, species)
    assert proof['certified'] and 'split' in proof and proof['heatCapacityBounds'][0] > 0
    for xi in (box[0], .5, box[1]):
        n = [a + v * xi for a, v in zip(n0, nu)]
        for T in (330., 390., 450.):
            h = mp.mpf('1e-8')
            Cv = (L.gas_internal_energy(species, n, T + h) - L.gas_internal_energy(species, n, T - h)) / (2 * h)
            assert proof['heatCapacityBounds'][0] <= Cv <= proof['heatCapacityBounds'][1]
            J = _independent_jacobian(species, [nu], n, T, volume)[0][0]
            assert proof['jacobianBounds'][0][0][0] <= J <= proof['jacobianBounds'][0][0][1]


def test_rigid_certificate_is_limited_to_the_ideal_gas_package_vapour():
    liquid = ce.PackagePhase(mezclas.Sistema('unifac-original-public', L.SPECIES, solo_liquido=True), 'liquido', anchor='liquid')
    with pytest.raises(LoweringError) as caught:
        certify_extent(liquid, [L.NU], [[1, 1], [1, 1], [0, 0], [0, 0]], [[.6, .65]], [340, 360], None, phase_id='liquido',
                       standard_state='pure_liquid_TP', thermal=True, volume=[1e-4, 1e-4])
    assert caught.value.diagnostics[0]['code'] == 'PROVIDER_UNSUPPORTED'


# --- closure primitive ------------------------------------------------------------------------------------
def test_vapour_state_at_fixed_volume(rigid):
    n = [.316, 7.316, 2.632, 2.052]
    U = float(L.gas_internal_energy(L.RIGID, n, 400))
    state = bridge.vapour_at_volume('unifac-original', L.RIGID, n, V, U, anchor='gas')
    assert abs(state['T'] - 400) < 1e-9 and state['V'] == V and state['single_phase_stable']
    assert abs(state['P'] - sum(n) * float(L.R) * 400 / V) < 1e-7
    capacity = mp.diff(lambda t: L.gas_internal_energy(L.RIGID, n, t), mp.mpf(400), h=mp.mpf('1e-10'))
    assert abs(state['dU_dT'] - float(capacity)) < 1e-6 * float(capacity)
    with pytest.raises(bridge.DerivedThermoError) as caught:      # above the package pressure range
        bridge.vapour_at_volume('unifac-original', L.RIGID, n, .05, U, anchor='gas')
    assert caught.value.code == 'OUT_OF_DOMAIN'
    with pytest.raises(bridge.DerivedThermoError) as caught:      # a cubic equation of state has U(T, V)
        bridge.vapour_at_volume(bridge.EOS_PAQUETES[0], ['7732-18-5', '64-17-5'], [1, 1], .1, U)
    assert caught.value.code == 'UNSUPPORTED_STATE'


# --- evidence and located rejections ----------------------------------------------------------------------
def test_report_discloses_the_rigid_feed_and_the_certificate(rigid):
    result = rigid['result']; derived = result['procedencia']['compilation']['derivedExecution']
    row, = derived['feedInitialization']
    assert (row['rigidVolumeSI'], row['feedTemperatureSI']) == (V, FEED_T)
    assert abs(row['pressureSI'] - sum(N0) * float(L.R) * FEED_T / V) < 1e-8
    assert abs(row['initialEnergySI'] - U0) <= 1e-12 * abs(U0) and 'another U(0)' in row['premise']
    assert derived['dae']['temperatureBox'] == list(map(float, T_BOX)) and 'C_v' in derived['dae']['determinant']
    assert derived['dae']['pressureBox'][0] <= float(rigid['P']) <= derived['dae']['pressureBox'][1]
    assert derived['thermodynamicClosures'][0]['specification'] == 'UV'
    assert leer_resultados(copy.deepcopy(result)) == result
    Path('.tmp').mkdir(exist_ok=True)
    Path('.tmp/f5-rigid-region-result.json').write_text(json.dumps(result), encoding='utf-8')   # frontend/verificar_equilibrium_reactions.mjs
    boxes = ('pressureBox', 'temperatureBox', 'heatCapacityBounds')
    for match, change in [('feedInitialization', lambda d: d['feedInitialization'][0].update(rigidVolumeSI=0)),
                          ('feedInitialization', lambda d: d['feedInitialization'][0].pop('rigidVolumeSI')),
                          *[('dae', lambda d, keys=keys: [d['dae'].pop(k) for k in keys]) for keys in (boxes, *((k,) for k in boxes))],
                          ('dae', lambda d: d['dae'].update(pressureBox=[2., 1.]))]:
        bad = copy.deepcopy(result); change(bad['procedencia']['compilation']['derivedExecution'])
        with pytest.raises(ErrorResultados, match=match) as caught:
            leer_resultados(bad)
        if any(k not in bad['procedencia']['compilation']['derivedExecution']['dae'] for k in boxes):
            assert 'This saved result lacks its proof intervals. Run the model again.' in str(caught.value)


def _rejection(model):
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(model)
    row = caught.value.diagnostics[0]
    return row['code'], row['path']


def _edited(model, key, text):
    model = copy.deepcopy(model)
    model['datos'][key]['declaracion']['texto'] = text
    return model


def test_a_pressure_datum_beside_the_rigid_volume_is_rejected(rigid):
    model = copy.deepcopy(rigid['datum'])
    region = model['motores']['equilibriumReactions']['volumes']['gas']
    model['motores']['derivedExecution']['parameters'][region['pressureId']] = 'gas.pressure'
    assert _rejection(model) == ('reaction_rigid_volume_unsupported', 'volumenes.gas.frontera')


def test_the_rigid_volume_must_be_bound_once_and_to_the_boundary_datum(rigid):
    parameters = rigid['datum']['motores']['derivedExecution']['parameters']
    bound = [key for key, data in parameters.items() if data == 'gas.rigidVolume']
    model = copy.deepcopy(rigid['datum']); selected = model['motores']['derivedExecution']['parameters']
    volume_id = next(k for k in bound if str(rigid['system'].quantities[k]) == 'V__gas(t)'); constant_id, = set(bound) - {volume_id}
    # The pressure bound in place of the volume.
    del selected[volume_id]; selected[model['motores']['equilibriumReactions']['volumes']['gas']['pressureId']] = 'gas.pressure'
    assert _rejection(model) == ('reaction_rigid_volume_unsupported', 'volumenes.gas.frontera')
    # Either volume quantity bound to another datum.
    for key in (volume_id, constant_id):
        model = copy.deepcopy(rigid['datum'])
        model['datos']['otherVolume'] = {**copy.deepcopy(model['datos']['gas.rigidVolume']), 'declaracion': {'texto': '5', 'unidad': 'm3'}}
        model['motores']['derivedExecution']['parameters'][key] = 'otherVolume'
        assert _rejection(model) == ('inconsistent_physical_binding', 'volumenes.gas.frontera')


def test_a_feed_equilibrium_outside_the_extent_box_names_the_box(rigid):
    model = _edited(_edited(rigid['model'], 'extentlowerDataId', '0.6'), 'extentupperDataId', '0.65')   # the equilibrium is at 0.684
    model = _edited(model, 'extentseedDataId', '0.62')
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(model)
    row = caught.value.diagnostics[0]
    assert row['code'] == 'nonlinear_domain' and row['stage'] == 'initialization' and '[0.6, 0.65] mol' in row['message'] and 'declared extent box' in row['message']


def test_extent_box_reaching_a_zero_amount_is_not_admitted(rigid):
    model = _edited(rigid['model'], 'extentlowerDataId', '0')
    assert _rejection(model) == ('reaction_amount_not_positive', 'motores.equilibriumReactions.volumes.gas.extents')


def test_unstable_or_mismatched_feed_is_located(rigid):
    assert _rejection(_edited(rigid['model'], 'feedTemperature', '290')) == ('invalid_initial_domain', PATH)
    assert _rejection(_edited(rigid['model'], 'feedTemperature', '5000')) == ('closure_out_of_domain', PATH)
    model = copy.deepcopy(rigid['model'])
    for i, value in enumerate((.5, 7.5, 3., 1.5), 1):            # the same conserved coordinates, half reacted
        model['datos'][f'declared{i}'] = {**copy.deepcopy(model['datos']['initial0']), 'declaracion': {'texto': repr(value), 'unidad': 'mol'}}
    model['datos']['declaredT'] = copy.deepcopy(model['datos']['feedTemperature'])
    model['volumenes'][0]['inicial'] = {'cantidades': {'base': 'molar', 'datoIds': {str(i): f'declared{i}' for i in range(1, 5)}},
                                        'energia': {'tipo': 'T', 'datoId': 'declaredT'}}
    assert _rejection(model) == ('reaction_feed_inventory_mismatch', PATH)


@pytest.mark.parametrize('phase, kind', [('liquido', 'liquid'), ('vapor', 'vapor')])
def test_psrk_rigid_region_names_the_missing_bounds(phase, kind):
    """The Peng-Robinson package has certified bounds (tests/test_f5_rigid_eos.py); PSRK has none."""
    package = 'psrk-unifac'
    region = SimpleNamespace(owner='gas', closure=SimpleNamespace(package=package, anchor='gas', single=True, kind=kind, spec='UV'))
    entry = {'provider': 'package', 'packageId': package, 'anchor': 'gas', 'phaseId': phase}
    volume = {'termodinamica': {'paqueteId': package}, 'frontera': {'tipo': 'rigida'}}
    with pytest.raises(LoweringError) as error:
        ReactionBlock._thermal_preconditions(region, None, volume, entry)
    assert error.value.diagnostics[0]['code'] == 'PROVIDER_UNSUPPORTED'
    assert error.value.diagnostics[0]['path'] == 'motores.equilibriumReactions.volumes.gas.packageId'


def test_rigid_liquid_without_a_pressure_datum_stays_rejected():
    """The package liquid is incompressible: V does not determine P, whether or not a pressure datum is bound."""
    model = L.thermal_author('liquid', L.SPECIES, L.NU, (1, 1, 0, 0), 'unifac-original', 'liquid', 'liquid', 101325., 0.,
                             (330, 370), (.61, .65), .64, rigid=True)
    region = model['motores']['equilibriumReactions']['volumes']['liquid']
    del model['motores']['derivedExecution']['parameters'][region['pressureId']]
    assert _rejection(model) == ('reaction_rigid_liquid_ill_posed', 'volumenes.liquid.frontera')


# --- recorded deduction of the pressure (operation state_derivative) ----------------------------------------
def test_pressure_is_deduced_from_the_package_potential_and_equals_the_executed_closure(rigid, deduced):
    system, ids, graph = deduced['system'], deduced['ids'], deduced['system'].graph
    t = sp.Symbol('t', real=True); q = lambda name: sp.Function(name + '__gas')(t)
    n = [q('n_' + str(i)) for i in range(1, 5)]
    rhs = graph.nodes[ids['pressure']].equation.rhs
    assert graph.nodes[ids['pressure']].equation.lhs == q('P')
    assert sp.simplify(rhs - next(s for s in rhs.free_symbols if s.name == 'gasConstant') * sum(n) * q('T') / q('V')) == 0
    # No row of the chain states the pressure: its declared relations are the chemical potentials only.
    chain, pending = set(), [ids['pressure']]
    while pending:
        key = pending.pop()
        if key not in chain:
            chain.add(key); pending.extend(graph.nodes[key].inputs)
    declared = [graph.nodes[k].equation.lhs for k in chain if graph.nodes[k].rule == 'declared_relation']
    assert sorted(map(str, declared)) == ['mu_%d__gas(t)' % i for i in range(1, 5)]
    assert {'thermodynamics.gas.fundamental', 'thermodynamics.gas.package-potential', 'thermodynamics.gas.volume-property'} <= chain
    assert system.closures[0].describe()['pressureRelationId'] == ids['pressure']
    assert 'pressureRelationId' not in rigid['system'].closures[0].describe()   # a Model that records no deduction says nothing
    # The relation evaluated on the published trajectory is the published pressure, and the 50-digit reference.
    result = deduced['result']; published = {name: _series(result, name + '__gas(t)')[-1] for name in ('T', 'P', *('n_%d' % i for i in range(1, 5)))}
    value = sum(published['n_%d' % i] for i in range(1, 5)) * float(L.R) * published['T'] / V
    assert abs(value / published['P'] - 1) < 1e-13 and abs(published['P'] - float(rigid['P'])) < 1e-7
    assert _series(result, 'extent(t)') == _series(rigid['result'], 'extent(t)')
    assert leer_resultados(copy.deepcopy(result)) == result
    Path('.tmp/f5-rigid-pressure-result.json').write_text(json.dumps(result), encoding='utf-8')   # frontend/verificar_equilibrium_reactions.mjs


@pytest.mark.parametrize('undone', range(1, 10))
def test_an_unfinished_pressure_deduction_is_admitted_by_the_same_proof(deduced, undone):
    """Undo keeps true rows, so the region still runs; the report names a deduced pressure only when P is isolated."""
    model = copy.deepcopy(deduced['model']); model['motores']['equationWorkbench']['cursor'] -= undone
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
    system = DerivedSystem(model)
    assert 'pressureRelationId' not in system.closures[0].describe()
    assert float(system.initial_closure[system.closures[0].P]) == float(deduced['system'].initial_closure[deduced['system'].closures[0].P])
    kinds = [row['kind'] for row in system.proof_conditions if 'HoldsForState' in row['latex']]
    assert set(kinds) == ({'state_identity'} if undone <= 3 else set())


def _extended(deduced, extend):
    """The rigid model with G_pkg(T, P, n) recorded and more shared operations after it."""
    model, ids = copy.deepcopy(deduced['model']), deduced['ids']
    a = L._SharedAuthor(model); a.definition = copy.deepcopy(model['motores']['equationWorkbench'])
    a.definition['cursor'] = int(ids['gibbs'].split('.')[1]); a.definition['operations'] = a.definition['operations'][:a.definition['cursor']]
    a.refresh()
    held = sorted((q for q in a.result.graph.nodes[ids['gibbs']].equation.atoms(sp.core.function.AppliedUndef) if len(q.args) == 1), key=str)
    key = extend(a, ids['gibbs'], held)
    model['motores']['equationWorkbench'] = a.definition
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
    return model, key


def _property(a, source, held, variable, root):
    variable = next(q for q in held if str(q) == variable)
    slope = a.append('state_derivative', 'thermodynamics', sources=[source], symbol=a.quantity(variable), held=[a.quantity(q) for q in held if q != variable],
                     reason='The package potential is a function of the independent T, P and amounts')
    root = 'thermodynamics.gas.' + root
    a.substitute(root, slope, next(iter(a.source.nodes[root].equation.atoms(sp.Derivative))), 'thermodynamics')
    return slope


def test_a_temperature_derivative_that_holds_the_standard_potentials_is_refused(deduced):
    """S = -dG/dT with mu_i0(T) held loses the standard entropies, so the row is false."""
    model, slope = _extended(deduced, lambda a, source, held: _property(a, source, held, 'T__gas(t)', 'entropy'))
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(model)
    row, = caught.value.diagnostics
    assert row['code'] == 'package_relation_mismatch' and row['equationId'] == slope and 'depend on the temperature' in str(caught.value)


def test_every_true_property_of_the_package_potential_is_admitted(deduced):
    """mu_1 = dG/dn_1 holds at held T, P, other amounts and standard potentials, which depend on T only."""
    model, _ = _extended(deduced, lambda a, source, held: _property(a, source, held, 'n_1__gas(t)', 'chemical-potential-1'))
    system = DerivedSystem(model)
    assert float(system.initial_closure[system.closures[0].P]) == float(deduced['system'].initial_closure[deduced['system'].closures[0].P])


def test_a_package_row_with_an_unproved_quantity_is_refused_by_name(deduced):
    def scaled(a, source, held):
        a.append('declare_symbol', 'thermodynamics', name='scale', unit='1')
        return a.append('multiply', 'thermodynamics', sources=[source], right=a.quantity(sp.Symbol('scale', real=True)))
    model, key = _extended(deduced, scaled)
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(model)
    row, = caught.value.diagnostics
    assert row['code'] == 'package_relation_unsupported' and row['equationId'] == key


def test_the_deduction_leaves_the_earlier_history_unchanged(rigid, deduced):
    old, new = (m['motores']['equationWorkbench']['operations'] for m in (rigid['model'], deduced['model']))
    assert new[:len(old)] == old and len(new) == len(old) + 9
    before, after = rigid['system'].graph.nodes, deduced['system'].graph.nodes
    assert all(sp.srepr(after[k].equation) == sp.srepr(node.equation) for k, node in before.items())


def test_a_recorded_pressure_that_is_not_the_executed_one_is_rejected(deduced):
    closure = copy.copy(deduced['system'].closures[0]); system = copy.copy(deduced['system'])
    symbol = next(s for q, s in system.parameter_symbols.items() if str(q) == 'gasConstant')
    system.parameter_values = {**system.parameter_values, symbol: system.parameter_values[symbol] * sp.Rational(1001, 1000)}
    closure.system = system
    with pytest.raises(LoweringError) as caught:
        closure._deduced_pressure()
    row, = caught.value.diagnostics
    assert row['code'] == 'pressure_relation_mismatch' and row['equationId'] == deduced['ids']['pressure']


def test_an_inert_species_takes_part_in_the_deduced_pressure():
    species, nu, n0 = [*L.RIGID[:3], '71-43-2', L.RIGID[3]], [-1, -1, -2, 0, 3], (1, 6, 4, 2, 0)   # benzene is inert
    energy = float(L.gas_internal_energy(species, n0, FEED_T))
    xi, T, P = L.coupled_rigid_reference(species, nu, n0, energy, V)
    datum = L.thermal_author('gas', species, nu, n0, 'unifac-original', 'vapor', 'gas', 2e4, energy, T_BOX,
                             (float(xi) - .05, float(xi) + .05), float(xi) + .01, rigid=True, rigid_volume=V)
    model, ids = L.deduce_vapour_pressure(datum, 'gas')
    system = DerivedSystem(model); result = resolve_system(system)
    assert system.closures[0].describe()['pressureRelationId'] == ids['pressure']
    assert abs(_series(result, 'P__gas(t)')[-1] - float(P)) < 1e-7 and abs(_series(result, 'extent(t)')[-1] - float(xi)) < 1e-10
