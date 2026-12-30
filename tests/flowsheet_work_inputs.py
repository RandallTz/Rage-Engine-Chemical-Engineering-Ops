"""Work connection between two flowsheet instances (F4): a hydraulic motor drives a laminar liquid brake.

Two separately recorded equipment templates, each one filled, rigid, adiabatic water
volume whose first law retains the boundary shear work (the shaft crossing the boundary),
W_tau = integral of (tau.v).n over the boundary, positive into the volume:

- `hydraulic-motor`: high-pressure water enters, low-pressure water leaves, and the shaft
  power is a prescribed datum (`solve.shaftPower`);
- `liquid-brake`: a rotor turns at a governed speed in a narrow gap; its recorded law is
  W_tau = mu(T) (omega R)^2 A / delta (laminar Couette flow in a gap much thinner than R)
  with the fluidity 1/mu quadratic in T, so the power depends on the brake's own temperature.

The flowsheet connects M.shaft to B.shaft (optional `work` key). The assembly replaces the
motor's prescribed power by minus the brake's resolved shear-work rate: one shaft power,
equal and opposite in the two first laws. Nothing here writes a balance, a closure value
or the coupled term.

Fresh test sources, never product-library examples. `authored()` caches the documents under
.tmp/flowsheet_work keyed by the input sources and data.
"""
import copy
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.balances import energy_derivation as energy  # noqa: E402
from core.compilador.derived import source_signature  # noqa: E402
from core.mathematics.dimensions import catalog  # noqa: E402
from core.modelo import leer_modelo_comun  # noqa: E402
from core.modelo.equation_workbench import build  # noqa: E402
from core.modelo.operation_journal import replay  # noqa: E402
from derived_closure_inputs import T, _datum  # noqa: E402
from jacketed_reactor_inputs import (COOLANT_IN, COOLANT_OUT, _balance, add_jacket_volume, jacket_shell,  # noqa: E402
                                     jacket_template)
from m1_acceptance import SharedAuthor  # noqa: E402

CACHE = ROOT / '.tmp' / 'flowsheet_work'
SOURCES = ['tests/flowsheet_work_inputs.py', 'tests/jacketed_reactor_inputs.py', 'tests/derived_closure_inputs.py', 'tests/m1_acceptance.py']
MOTOR, BRAKE = 'motor', 'brake'

# Viscosity of liquid water at 0.1 MPa, mPa s: 1.0016 at 293.15 K, 0.6527 at 313.15 K, 0.4660 at 333.15 K (IAPWS values).
# The fluidity 1/mu is nearly linear in T, so a quadratic through the three points is within 0.1 % between them.
_F0, _F1, _F2 = 1 / 1.0016e-3, 1 / .6527e-3, 1 / .4660e-3
VISCOSITY = {'mu0': 1.0016e-3, 'T0': 293.15, 'b': (4 * _F1 - _F2 - 3 * _F0) / (40 * _F0), 'c': (_F2 - 2 * _F1 + _F0) / (800 * _F0)}
VISCOSITY_SOURCE = {'kind': 'three-point fit', 'citation': 'Quadratic fluidity through the IAPWS viscosity of liquid water at 293.15, 313.15 and 333.15 K (0.1 MPa)',
                    'validRange': '293-333 K'}
# Exponential law through the 293.15 K and 333.15 K viscosities (b = ln(mu0/mu2)/40 K); 2 % off at 313.15 K.
EXPONENTIAL = {'b': math.log(1.0016 / .4660) / 40}
EXPONENTIAL_SOURCE = {'kind': 'two-point fit', 'citation': 'Exponential viscosity through the IAPWS viscosity of liquid water at 293.15 and 333.15 K (0.1 MPa)',
                      'validRange': '293-333 K'}
# Motor: 0.1 kg/s over 0.35 MPa is 35 W of ideal hydraulic power, more than the shaft takes (the package admits P <= 0.5 MPa).
MOTOR_DATA = dict(Pj=101325., Pin=4.5e5, Tin=300., Tj0=300., mj0=2., coolantFlow=.1, W=-10., tf=3000.)
# Brake: tip speed 5 m/s, gap 0.1 mm, Re = rho v delta/mu about 500-800, Taylor number (delta/R) Re^2 about 500-1300 < 1708: laminar.
BRAKE_DATA = dict(Pj=101325., Pin=101325., Tin=295., Tj0=295., mj0=.1, coolantFlow=2e-4, tf=3000.,
                  omega=100., R=.05, delta=1e-4, area=2 * math.pi * .05 * .2, **VISCOSITY)
PREMISE = {'kind': 'prescribed_flows', 'reason': 'An external pump sets the through-flow and the rigid filled volume returns it; '
                                                'no flow of this equipment is set by its own momentum balance'}
ENERGY_ACTIONS = ('start', 'pressure_stress', 'no_kinetic', 'no_body_work', 'no_volume_source', 'adiabatic',
                  'integrate', 'reynolds', 'total', 'enthalpy', 'uniform_state', 'uniform_pressure', 'prescribed_pressure')


def source(owner, data):
    """One filled water volume (the jacket shell) whose energy journal keeps the boundary shear work."""
    model = jacket_shell(data)
    add_jacket_volume(model, data, owner)
    journal = {'format': 'rage.energy-derivation', 'version': 1, 'volumes': {}}
    for action in ENERGY_ACTIONS:
        journal = energy.edit_journal(journal, owner, {'kind': action})
    model['motores']['energyDerivation'] = journal
    model['volumenes'][0]['supuestos']['energia'].update(replay(journal['volumes'][owner], energy.fundamental, energy.normalize)[-1])
    return leer_modelo_comun(model)


def template(identity, owner, direction):
    value = jacket_template(owner)
    value.update(id=identity, momentumPremise=copy.deepcopy(PREMISE))
    value['recipe']['journals'] = [k for k in value['recipe']['journals'] if k != 'momentumDerivation']
    value['ports'][2] = {'id': 'shaft', 'volumeId': owner, 'direction': direction, 'kind': 'work',
                         'boundary': {'type': 'term', 'id': 'trabajo_viscoso'}, 'variables': {'power': {'unitSI': 'W'}}}
    return value


def _through_flow(author, j, flow=None):
    """Matter and stream enthalpies of a filled rigid single-liquid volume; returns the rows and the open energy row.

    `flow` is (expression, reason) of a flow that the equipment sets; by default the flow is the datum throughFlow.
    """
    add, q = author.append, author.quantity
    f = lambda name: sp.Function(name)(T)
    qin, qout = f(f'q__{COOLANT_IN}__1'), f(f'q__{COOLANT_OUT}__1')
    if flow is None:
        add('declare_symbol', name='throughFlow', unit='kg/s')
    rate, reason = flow or ('throughFlow', 'Prescribed supply: the external pump sets the entering mass flow')
    supply = author.relation(q(qin), rate, reason, kind='constitutive')
    returned = author.relation(q(qout), rate, 'Filled rigid volume of one liquid whose molar volume the package takes as constant: '
                               'the outlet carries the supply rate', kind='constitutive')
    mass = author.substitute(_balance(author, 'matter', j, f(f'm__{j}__1')), supply, qin)
    out = {'mass': author.substitute(mass, returned, qout), 'return': returned}
    current = _balance(author, 'energy', j, f('H__' + j))
    current = author.substitute(current, supply, qin, 'energy')
    current = author.substitute(current, returned, qout, 'energy')
    average = f('energy_average_0__' + COOLANT_IN)
    inlet = author.relation(q(average), q(f('inlet_specific_enthalpy__' + COOLANT_IN)),
                            'Inlet stream specific enthalpy at its declared exterior state (package)', 'energy', 'constitutive')
    current = author.substitute(current, inlet, average, 'energy')
    add('declare_function', 'energy', name='outletMolarEnthalpy', unit='J/mol', dependencies=[q(T)])
    donor = author.relation('outletMolarEnthalpy', q(f(f'phase_h__{j}__L')),
                            'The outlet draws the liquid of the volume at its thermodynamic state (negligible stream kinetic energy)', 'energy', 'constitutive')
    average = f('energy_average_0__' + COOLANT_OUT)
    basis = author.relation(f"{q(average)}*{q(f(f'phase_M__{j}__L'))}", 'outletMolarEnthalpy',
                            'Definition of molar enthalpy from mass-specific enthalpy and the mean molar mass', 'energy', 'definition')
    basis = author.substitute(basis, donor, f('outletMolarEnthalpy'), 'energy')
    out['enthalpy.out'] = add('isolate', 'energy', sources=[basis], symbol=q(average))
    out['open'] = author.substitute(current, out['enthalpy.out'], average, 'energy')
    return out


def _finish(author, out, owner, data, parameters, identity, name, direction):
    author.model['template'] = template(identity, owner, direction)
    model, _, _ = author.finish({})
    replayed = build(model)
    quantities = {**catalog(replayed.graph, replayed.units), **replayed.introduced}
    named = lambda text: next(k for k, v in quantities.items() if str(v) == text)
    j = owner
    selection = {'format': 'rage.derived-execution', 'version': 1, 'sourceSignature': None, 'timeId': named('t'),
                 'states': [{'quantityId': named(f'm__{j}__1(t)'), 'equationId': out['mass']}, {'quantityId': named(f'H__{j}(t)'), 'equationId': out['energy']}],
                 'parameters': {named(f'P__{j}(t)'): j + '.pressure', named('throughFlow'): _datum(model, 'service.flow', data['coolantFlow'], 'kg/s')},
                 'initialValues': {named(f'm__{j}__1(t)'): j + '.mass', named(f'T__{j}(t)'): j + '.temperature'}, 'initialEquations': [],
                 'reconstructions': [{'quantityId': named(text), 'equationId': key} for text, key in [
                     (f'n_1__{j}(t)', f'thermodynamics.{j}.component-amount-1'), (f'm_total__{j}(t)', f'matter.{j}.total-definition'),
                     (f'q__{COOLANT_OUT}__1(t)', out['return']), (f'energy_average_0__{COOLANT_OUT}(t)', out['enthalpy.out']),
                     (f'energy_viscous_rate__{j}(t)', out['work'])]], 'checks': []}
    for text, (key, value, unit) in parameters.items():
        selection['parameters'][named(text)] = _datum(model, key, value, unit)
    model['estudio'] = {'tipo': 'temporal', 'tiempoId': _datum(model, 'solve.tf', data['tf'], 's', 'estudio'),
                        'metodoSolicitado': 'bdf', 'muestras': 61, 'rtol': 1e-9, 'atol': {'cantidad': 1e-9, 'energia': 1e-3}}
    model['motores']['derivedExecution'] = selection
    model.update(id=identity, nombre=name)
    selection['sourceSignature'] = source_signature(model, replayed)
    return model


def author_motor(data=None):
    data = dict(MOTOR_DATA) if data is None else data
    author = SharedAuthor(source(MOTOR, data))
    out = _through_flow(author, MOTOR)
    shaft = sp.Function('energy_viscous_rate__' + MOTOR)(T)
    author.append('declare_symbol', 'energy', name='shaftPower', unit='W')
    out['work'] = author.relation(author.quantity(shaft), 'shaftPower', 'Prescribed shaft power: the only boundary part with tangential motion '
                                  'is the section through the output shaft; positive into the water', 'energy', 'constitutive')
    out['energy'] = author.substitute(out['open'], out['work'], shaft, 'energy')
    return _finish(author, out, MOTOR, data, {'shaftPower': ('solve.shaftPower', data['W'], 'W')},
                   'hydraulic-motor', 'Hydraulic motor with a prescribed shaft power (test)', 'outlet')


def author_brake(data=None, exponential=False, upper='373'):
    """The brake; `exponential` records mu0*exp(-b*(T-T0)) and a temperature premise instead of the quadratic fluidity (W-1, W-3)."""
    data = dict(BRAKE_DATA) if data is None else data
    author = SharedAuthor(source(BRAKE, data))
    out = _through_flow(author, BRAKE)
    add, q = author.append, author.quantity
    temperature, shaft = sp.Function('T__' + BRAKE)(T), sp.Function('energy_viscous_rate__' + BRAKE)(T)
    symbols = {'referenceViscosity': ('brake.mu0', data['mu0'], 'Pa*s'), 'fluiditySlope': ('brake.b', data['b'], '1/K'), 'fluidityCurvature': ('brake.c', data['c'], '1/K^2'),
               'referenceTemperature': ('brake.T0', data['T0'], 'K'), 'rotorSpeed': ('brake.omega', data['omega'], '1/s'),
               'rotorRadius': ('brake.R', data['R'], 'm'), 'gapWidth': ('brake.delta', data['delta'], 'm'), 'wettedArea': ('brake.area', data['area'], 'm2')}
    if exponential:
        symbols.pop('fluidityCurvature')
    for name, (_, _, unit) in symbols.items():
        add('declare_symbol', 'energy', name=name, unit=unit)
    for name, unit in [('liquidViscosity', 'Pa*s'), ('wallShearStress', 'Pa')]:
        add('declare_function', 'energy', name=name, unit=unit, dependencies=[q(T)])
    viscosity = add('declare_relation', 'energy', left='liquidViscosity', relationKind='constitutive', source=EXPONENTIAL_SOURCE,
                    right=f'referenceViscosity*exp(-fluiditySlope*({q(temperature)}-referenceTemperature))',
                    reason='Viscosity of the liquid, exponential in temperature, at the uniform temperature of the volume') if exponential else \
                add('declare_relation', 'energy', left='liquidViscosity', relationKind='constitutive', source=VISCOSITY_SOURCE,
                    right=f'referenceViscosity/(1+fluiditySlope*({q(temperature)}-referenceTemperature)+fluidityCurvature*({q(temperature)}-referenceTemperature)^2)',
                    reason='Viscosity of the liquid, with fluidity quadratic in temperature, at the uniform temperature of the volume')
    stress = author.relation('wallShearStress', 'liquidViscosity*rotorSpeed*rotorRadius/gapWidth',
                             'Newtonian laminar Couette flow in a gap much thinner than the rotor radius: linear velocity profile, no Taylor vortices', 'energy', 'constitutive')
    stress = author.substitute(stress, viscosity, sp.Function('liquidViscosity')(T), 'energy')
    work = author.relation(q(shaft), 'wallShearStress*rotorSpeed*rotorRadius*wettedArea',
                           'Boundary shear work over the moving rotor surface: uniform traction times surface speed times wetted area, positive '
                           'into the liquid; the fixed walls do no work', 'energy', 'constitutive')
    out['work'] = author.substitute(work, stress, sp.Function('wallShearStress')(T), 'energy')
    out['energy'] = author.substitute(out['open'], out['work'], shaft, 'energy')
    add('declare_domain', 'energy', sources=[out['energy']], symbol='gapWidth', domain='positive', reason='Positive gap')
    if exponential:   # a premise on a quantity whose name carries the volume identity
        add('declare_domain', 'energy', sources=[viscosity], symbol=q(temperature), domain='interval', lower='273', upper=upper,
            lowerOpen=False, upperOpen=False, reason='Fitted range of the exponential viscosity law, extended to the liquid range')
        add('declare_domain', sources=[out['return']], symbol=q(sp.Function(f'q__{COOLANT_OUT}__1')(T)), domain='positive', reason='The outlet flow leaves the volume')
    return _finish(author, out, BRAKE, data, symbols, 'liquid-brake', 'Laminar liquid brake at a governed speed (test)', 'inlet')


def _cached(name, factory):
    digest = hashlib.sha256()
    for path in SOURCES:
        digest.update((ROOT / path).read_bytes())
    path = CACHE / f'{name}-{digest.hexdigest()[:16]}.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    document = factory()
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False), encoding='utf-8')
    return document


def authored():
    """(motor, brake) recorded documents, authored once per input revision."""
    return _cached('motor', author_motor), _cached('brake', author_brake)


def authored_exponential():
    """The brake with the exponential viscosity law (test source of findings W-1 and W-3)."""
    return _cached('brake-exponential', lambda: author_brake({**BRAKE_DATA, **EXPONENTIAL}, exponential=True))


def authored_limited(upper='303'):
    """The exponential brake whose recorded temperature range ends below its steady temperature (finding RE-1)."""
    return _cached('brake-limited-' + upper, lambda: author_brake({**BRAKE_DATA, **EXPONENTIAL}, exponential=True, upper=upper))


def work_flowsheet(motor, brake, tf=3000., samples=61, law='to'):
    """Shell model: M.shaft -> B.shaft work connection; every material port exposed."""
    from flowsheet_heat_inputs import _study_datum
    model = {'formato': 'rage.modelo', 'version': 0, 'id': 'shaft-flowsheet', 'nombre': 'Hydraulic motor and liquid brake as two instances (test)',
             'componentes': [], 'termodinamica': {'paquetes': []}, 'volumenes': [], 'corrientes': [], 'intercambios': [],
             'datos': {}, 'matematico': None, 'estudio': None, 'motores': {}, 'procedencia': {'tipo': 'nuevo'}}
    model['estudio'] = {'tipo': 'temporal', 'tiempoId': _study_datum(model, 'flowsheet.tf', tf, 's'), 'metodoSolicitado': 'bdf',
                        'muestras': samples, 'rtol': 1e-11, 'atol': {'cantidad': 1e-9, 'energia': 1e-5}}   # H is about 3e7 J: rtol 1e-9 alone is 1e-5 K
    model['flowsheet'] = {
        'format': 'rage.flowsheet', 'version': 1, 'id': 'shaft', 'templates': {'motor': copy.deepcopy(motor), 'brake': copy.deepcopy(brake)},
        'instances': [{'id': 'M', 'template': 'motor', 'data': {}}, {'id': 'B', 'template': 'brake', 'data': {}}],
        'connections': [{'id': 'coupling', 'from': {'instance': 'M', 'port': 'shaft'}, 'to': {'instance': 'B', 'port': 'shaft'},
                         'work': {'law': law, 'prescribedPower': 'solve.shaftPower'}}],
        'exposures': [{'id': i.lower() + '-' + p, 'instance': i, 'port': p} for i in 'MB' for p in ('supply', 'return')], 'recycles': []}
    return model


# --- independent reference (package enthalpies from the chemical potential; no engine expression) ---

def brake_power(temperature, data=BRAKE_DATA):
    speed = data['omega'] * data['R']
    rise = temperature - data['T0']
    viscosity = data['mu0'] / (1 + data['b'] * rise + data['c'] * rise ** 2)
    return viscosity * speed / data['delta'] * speed * data['area']


def water_enthalpy():
    """Liquid enthalpy per kg from the package chemical potential, h = mu - T dmu/dT, as h(T, P) and its spline at 0.101325 MPa.

    A five-point difference with 0.5 K spacing keeps truncation and rounding far below the 1e-6 K compared here;
    the 1 mK two-point difference of the jacket reference carries rounding noise of several 1e-6 K.
    """
    from core import mezclas
    from core.reactions.chemical_equilibrium import PackagePhase
    from jacketed_reactor_inputs import PACKAGE_ID, WATER
    from scipy.interpolate import CubicSpline
    phase = PackagePhase(mezclas.Sistema(PACKAGE_ID, [WATER], solo_liquido=True), 'liquido', anchor='liquid')
    M, one, d = float(phase.sistema.M[0]), np.array([1.0]), .5

    def h(temperature, pressure):
        mu = lambda shift: float(phase.mu(temperature + shift, pressure, one)[0])
        return (mu(0.) - temperature * (8 * (mu(d) - mu(-d)) - mu(2 * d) + mu(-2 * d)) / (12 * d)) / M
    grid = np.arange(290., 345.1, .5)
    return h, CubicSpline(grid, [h(v, 101325.) for v in grid])


def reference_pair(times):
    """DOP853 of the two first laws in temperature form, and their joint stationary root (brentq)."""
    from scipy.integrate import solve_ivp
    from scipy.optimize import brentq
    h, liquid = water_enthalpy()
    cp = liquid.derivative()
    m, b = MOTOR_DATA, BRAKE_DATA
    hm, hb = h(m['Tin'], m['Pin']), h(b['Tin'], b['Pin'])

    def rhs(t, y):   # both masses are constant (equal supply and return), so dH/dt = m cp dT/dt at constant pressure
        power = brake_power(y[1])
        return [(m['coolantFlow'] * (hm - liquid(y[0])) - power) / (m['mj0'] * cp(y[0])),
                (b['coolantFlow'] * (hb - liquid(y[1])) + power) / (b['mj0'] * cp(y[1]))]
    solution = solve_ivp(rhs, (0, float(times[-1])), [m['Tj0'], b['Tj0']], method='DOP853', rtol=1e-12, atol=1e-10, t_eval=times)
    steady_b = brentq(lambda v: b['coolantFlow'] * (hb - liquid(v)) + brake_power(v), 291., 344., xtol=1e-11)
    steady_m = brentq(lambda v: m['coolantFlow'] * (hm - liquid(v)) - brake_power(steady_b), 291., 344., xtol=1e-11)
    return solution.y, (steady_m, steady_b)


if __name__ == '__main__':
    import time
    for name, factory in (('motor', author_motor), ('brake', author_brake)):
        if name in sys.argv[1:] or len(sys.argv) == 1:
            started = time.time()
            _cached(name, factory)
            print(name, 'authored in %.0f s' % (time.time() - started))
