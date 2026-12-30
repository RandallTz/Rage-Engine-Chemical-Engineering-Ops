"""Heated vessel with liquid water and air: with a gas outlet to an exterior pressure, or closed.

The same author builds both cases. They differ only in the outgoing stream and in the momentum journal that
gives its flow. No pressure or temperature is prescribed inside the volume: the recorded package closes a
rigid volume from its component masses and its internal energy.
"""
import copy
import math

import numpy as np
import sympy as sp

from core.balances import energy_derivation as energy
from core.balances import material_derivation as material
from core.balances import momentum_derivation as momentum
from core.modelo import leer_modelo_comun
from core.modelo.equation_workbench import build
from core.compilador.derived import source_signature
from core.mathematics.dimensions import catalog
from core.modelo.operation_journal import replay
from core.termodinamica import derivation as thermodynamics
from m1_acceptance import SharedAuthor, thermal_source

T = sp.Symbol('t', real=True)
OWNER = 'drum'
PACKAGE = 'ideal-gas-henry'
SPECIES = (('water', 'H2O', '7732-18-5'), ('nitrogen', 'N2', '7727-37-9'), ('oxygen', 'O2', '7782-44-7'))
COMPONENTS = (1, 2, 3)

# Discharge coefficient of a convergent opening. The range is a statement about the opening, not a fitted value.
DISCHARGE = {'kind': 'empirical correlation',
             'citation': 'Kayser and Shambaugh, Discharge coefficients for compressible flow through small-diameter orifices and convergent nozzles, '
                         'Chem. Eng. Sci. 46 (1991) 1697-1711: the coefficient of a rounded entry depends on the Reynolds number of the smallest section',
             'validRange': 'Short opening with a rounded entry and a Reynolds number above about 20000, where the coefficient changes slowly. '
                           'Below it the coefficient is smaller. The value 0.95 is a declared datum, not a value of the paper'}
POT = {'V': 3.0e-3, 'water': 2.0, 'T0': 283.15, 'P0': 101335.0, 'Pext': 101325.0, 'Q': 2000.0, 'area': 5.0e-6, 'Cd': 0.95,
       'kappa': 1.33,      # ideal-gas cp/(cp - R) of steam, Poling cp record: 1.331 at 283 K, 1.317 at 423 K; dry air 1.40
       'tf': 600.0, 'samples': 61, 'method': 'bdf', 'rtol': 1e-8}


def package():
    from core import mezclas
    return mezclas.Sistema(PACKAGE, [cas for _, _, cas in SPECIES])


def initial_masses(data):
    """Air that fills the free volume at T0 and P0 over the declared water; computed, never adjusted afterwards."""
    from scipy.optimize import brentq
    s = package()
    M = np.asarray(s.M, dtype=float)
    water = data['water'] / M[0]
    amounts = lambda air: np.array([water, .79 * air, .21 * air])
    excess = lambda air: s.equilibrio_TP(data['T0'], data['P0'], amounts(air)).V - data['V']
    guess = data['P0'] * data['V'] / (8.314462618 * data['T0'])
    return amounts(brentq(excess, guess * .05, guess * 3, xtol=1e-15, rtol=1e-14)) * M


def _datum(model, key, value, unit, role='parametro'):
    model['datos'][key] = {'magnitud': key, 'funcion': role, 'declaracion': {'texto': repr(float(value)), 'unidad': unit},
                           'origen': {'propietarioId': 'estudio', 'ruta': key}}
    return key


def _initial_data(model, data):
    values = [*initial_masses(data), data['T0']]
    for name, value in zip(('.mass', '.mass2', '.mass3', '.temperature'), values):
        model['datos'][OWNER + name]['declaracion']['texto'] = repr(float(value))


def pot_source(data=POT, *, outlet=True, drain=False, name='Heated vessel (test)'):
    model = thermal_source((OWNER,))
    model.update(id='heated-vessel', nombre=name)
    model['componentes'] = [{'id': i, 'nombre': label, 'simbolo': symbol, 'identidadQuimica': {'cas': cas}}
                            for i, (label, symbol, cas) in enumerate(SPECIES, 1)]
    volume = model['volumenes'][0]
    volume['componenteIds'] = list(COMPONENTS)
    for i in COMPONENTS:
        key = OWNER + ('.mass' if i == 1 else f'.mass{i}')
        model['datos'][key] = copy.deepcopy(model['datos'][OWNER + '.mass'])
        volume['inicial']['cantidades']['datoIds'][str(i)] = key
    _initial_data(model, data)
    model['termodinamica'] = {'paquetes': [{'id': 'pkg', 'modelo': {'id': PACKAGE, 'version': '1'}}]}
    volume['termodinamica'] = {'tipo': 'equilibrio', 'paqueteId': 'pkg', 'politica': {
        'cantidad': 'sin_restriccion', 'cambioInterno': 'permitido', 'evaluacion': 'equilibrio_estable'}}
    journal = {'format': 'rage.material-derivation', 'version': 1, 'volumes': {}}
    for action in ('start', 'no_reaction', 'fixed_boundary', 'integrate', 'total', 'impermeable_remainder'):
        journal = material.edit_journal(journal, OWNER, {'kind': action})
    model['motores']['materialDerivation'] = journal
    volume['supuestos']['materia'] = material.replay_volume(journal['volumes'][OWNER])[-1]
    ej = {'format': 'rage.energy-derivation', 'version': 1, 'volumes': {}}
    for action in ('start', 'pressure_stress', 'no_kinetic', 'no_viscous_work', 'no_body_work', 'no_volume_source', 'integrate', 'reynolds',
                   'total', *(('enthalpy',) if outlet else ()), 'uniform_state', 'uniform_pressure'):
        ej = energy.edit_journal(ej, OWNER, {'kind': action})
    model['motores']['energyDerivation'] = ej
    tj = {'format': thermodynamics.FORMAT, 'version': 1, 'volumes': {}}
    tj = thermodynamics.edit_journal(tj, OWNER, {'kind': 'start'})
    tj = thermodynamics.edit_journal(tj, OWNER, {'kind': 'select_closure'}, thermodynamics.expected_closure(model, volume))
    model['motores']['thermodynamicDerivation'] = tj
    es = replay(ej['volumes'][OWNER], energy.fundamental, energy.normalize)[-1]
    ts = replay(tj['volumes'][OWNER], thermodynamics.fundamental, thermodynamics.normalize)[-1]
    volume['supuestos']['energia'] = {**es, **{k: v for k, v in ts.items() if k != 'closure'}}
    _datum(model, OWNER + '.volume', data['V'], 'm3', 'frontera')
    volume['frontera'] = {'tipo': 'rigida', 'datoId': OWNER + '.volume'}
    model['corrientes'] = []
    if outlet:
        model['corrientes'].append({'id': 'outlet', 'desde': OWNER, 'hasta': None, 'componenteIds': list(COMPONENTS), 'mecanismo': 'convectivo',
                                    'constante': False, 'materia': {'modo': 'por_componente', 'base': 'masica', 'caudalIds': {}}})
        if drain:
            model['corrientes'].append({**copy.deepcopy(model['corrientes'][0]), 'id': 'drain'})
        volume['balances']['momento'] = True
        mj = momentum.edit_journal({'format': momentum.FORMAT, 'version': 1, 'volumes': {}}, OWNER, {'kind': 'start'})
        for flag in ('pressureStress', 'massContinuity', 'negligibleViscousStress', 'negligibleBodyForce', 'zeroVelocityY', 'zeroVelocityZ',
                     'zeroLocalAccumulation', 'isentropicExpansion', 'stagnantInterior', 'subsonicOutlet'):
            mj = momentum.edit_journal(mj, OWNER, {'kind': 'set_assumption', 'name': flag, 'value': True})
        model['motores']['momentumDerivation'] = mj
    return leer_modelo_comun(model)


def author_pot(data=POT, *, outlet=True, prescribed=(), drain=False, wrong=None, substituted=False):
    """`prescribed` names the families ('matter', 'energy') whose balances take a declared flow instead of the deduced one.
    Such a model is wrong on purpose: the admission must refuse it. `wrong` changes one recorded law (see `law`), also to
    write a correct law in another form. `drain` adds a liquid outlet with a declared flow.
    `substituted` replaces the outlet flow and the flux by their laws in the balances."""
    wrong = wrong or {}
    law = lambda name, text: wrong.get(name, '{}').replace('{}', text)  # noqa: E731
    author = SharedAuthor(pot_source(data, outlet=outlet, drain=drain))
    add, q, o = author.append, author.quantity, OWNER
    f = lambda name: sp.Function(name)(T)  # noqa: E731
    names = {}
    for name, unit in [('heatDuty', 'W'), *([('dischargeCoefficient', '1'), ('outletArea', 'm2'), ('exteriorPressure', 'Pa')] if outlet else [])]:
        add('declare_symbol', name=name, unit=unit)
    out = {'data': data, 'outlet': outlet}
    if outlet:
        gas = wrong.get('phase', 'V')
        of = lambda label: {k: q(f(f'phase_{k}__{o}__{label}')) for k in ('h', 'v', 'M', 'amount')}  # noqa: E731
        molar = of(gas)
        mean = '+'.join(q(f(f'phase_x_{i}__{o}__V')) + '*' + q(sp.Symbol(f'molar_mass_{i}__{o}', real=True)) for i in COMPONENTS)
        wrong = {k: v.replace('<sum x M>', '(' + mean + ')').replace('<v>', molar['v'])
                 .replace('<x3>', q(f(f'phase_x_3__{o}__V'))).replace('<m1>', q(f(f'm__{o}__1'))).replace('<m>', q(f(f'm_total__{o}')))
                 .replace('<U>', q(f(f'U__{o}'))).replace('<V>', q(f(f'V__{o}'))).replace('<G>', q(f(f'G_outlet__{o}'))) for k, v in wrong.items()}
        for symbol, right, reason, kind in [
                (f(f'p_r__{o}'), law('p_r', q(f(f'P__{o}'))), 'The stagnant interior has the uniform pressure of the volume', 'constitutive'),
                (f(f'rho_r__{o}'), law('rho_r', f"{molar['M']}/{molar['v']}"), 'The stream is drawn from the gas phase of the volume', 'constitutive'),
                (f(f'p_exterior__{o}'), law('p_exterior', 'exteriorPressure'), 'Prescribed pressure outside the volume', 'constitutive')]:
            relation = author.relation(q(symbol), right, reason, 'momentum', kind)
            out.setdefault('interior', []).append((symbol, relation))
        add('declare_function', name='outletMassFlow', unit='kg/s', dependencies=[q(T)])
        G = f(f'G_outlet__{o}')
        out['flow'] = add('declare_relation', 'momentum', left='outletMassFlow', right=law('W', f'dischargeCoefficient*outletArea*{q(G)}'), relationKind='constitutive',
                        reason='The real stream carries a declared fraction of the ideal mass flow of the smallest section', source=DISCHARGE)
        add('declare_domain', 'momentum', sources=[out['flow']], symbol='dischargeCoefficient', domain='interval', lower='0.8', upper='1',
            lowerOpen=False, upperOpen=False, reason='Range of the discharge coefficient of a rounded opening')
        add('declare_domain', 'momentum', sources=[out['flow']], symbol='outletArea', domain='positive', reason='Positive area of the smallest section')
        add('declare_function', name='gasVolume', unit='m3', dependencies=[q(T)])
        out['gasVolume'] = author.relation('gasVolume', f"{molar['amount']}*{molar['v']}", 'Volume of the gas phase', kind='definition')
        add('declare_domain', sources=[out['gasVolume']], symbol='gasVolume', domain='positive', reason='The drawn gas phase is present')
    if prescribed or drain:
        add('declare_symbol', name='declaredFlow', unit='kg/s')

    def stream_law(i, family):
        key, rate, reason = (f'outlet.{i}', 'outletMassFlow', 'The outgoing stream has the composition of the gas phase of the volume')
        if family in prescribed:
            key, rate, reason = (f'declared.{i}', law('declared', 'declaredFlow'), 'Declared flow of the outgoing stream')
        if key not in out:
            M = q(sp.Symbol(f'molar_mass_{i}__{o}', real=True))
            out[key] = author.relation(q(f(f'q__outlet__{i}')), f"{rate}*{law('x', q(f(f'phase_x_{i}__{o}__{gas}')))}*{M}/{molar['M']}", reason, kind='constitutive')
            if substituted:
                out[key] = author.substitute(out[key], out['flow'], f('outletMassFlow'))
                out[key] = author.substitute(out[key], f'momentum.{o}.expansion.mass-flux', G)
        return out[key]
    for i in COMPONENTS:
        mass = f(f'm__{o}__{i}')
        current = next(k for k in author.selected if k.startswith(f'matter.{o}.') and author.source.nodes[k].equation.lhs == sp.diff(mass, T))
        if outlet:
            current = author.substitute(current, stream_law(i, 'matter'), f(f'q__outlet__{i}'))
        if drain:
            liquid = of('L')
            out[f'drain.{i}'] = author.relation(q(f(f'q__drain__{i}')), f"declaredFlow*{q(f(f'phase_x_{i}__{o}__L'))}*"
                f"{q(sp.Symbol(f'molar_mass_{i}__{o}', real=True))}/{liquid['M']}", 'Declared flow of liquid from the volume', kind='constitutive')
            current = author.substitute(current, out[f'drain.{i}'], f(f'q__drain__{i}'))
        out[f'mass.{i}'] = current
    U = f('U__' + o)
    current = next(k for k in author.selected if k.startswith(f'energy.{o}.') and author.source.nodes[k].equation.lhs == sp.diff(U, T))
    if outlet:
        for i in COMPONENTS:
            current = author.substitute(current, stream_law(i, 'energy'), f(f'q__outlet__{i}'), 'energy')
        average = f('energy_average_0__outlet')
        out['enthalpy'] = author.relation(q(average), law('h', f"{molar['h']}/{molar['M']}"),
            'The outgoing stream has the enthalpy of the gas phase; with a stagnant interior this is also its total enthalpy at the outlet', 'energy', 'constitutive')
        current = author.substitute(current, out['enthalpy'], average, 'energy')
        if drain:
            for i in COMPONENTS:
                current = author.substitute(current, out[f'drain.{i}'], f(f'q__drain__{i}'), 'energy')
            average = f('energy_average_0__drain')
            enthalpy = author.relation(q(average), f"{liquid['h']}/{liquid['M']}", 'The drained liquid has the enthalpy of the liquid phase', 'energy', 'constitutive')
            current = author.substitute(current, enthalpy, average, 'energy')
    heat = author.relation(q(f('energy_heat_rate__' + o)), law('heat', 'heatDuty'), 'Prescribed heat duty', 'energy')
    out['energy'] = author.substitute(current, heat, f('energy_heat_rate__' + o), 'energy')
    return author, out


def select_pot(author, out):
    """One run of the authored model with the data of out['data']; the recorded operations do not depend on them."""
    data = out['data']
    model, _, _ = author.finish({})
    model = copy.deepcopy(model)
    _initial_data(model, data)
    replayed = build(model)
    quantities = {**catalog(replayed.graph, replayed.units), **replayed.introduced}
    named = lambda name: next(k for k, v in quantities.items() if str(v) == name)  # noqa: E731
    o = OWNER
    sel = {'format': 'rage.derived-execution', 'version': 1, 'sourceSignature': source_signature(model, replayed), 'timeId': named('t'),
           'states': [], 'parameters': {}, 'initialValues': {}, 'initialEquations': [], 'reconstructions': [], 'checks': []}
    for i in COMPONENTS:
        sel['states'].append({'quantityId': named(f'm__{o}__{i}(t)'), 'equationId': out[f'mass.{i}']})
        sel['initialValues'][named(f'm__{o}__{i}(t)')] = o + ('.mass' if i == 1 else f'.mass{i}')
        sel['reconstructions'].append({'quantityId': named(f'n_{i}__{o}(t)'), 'equationId': f'thermodynamics.{o}.component-amount-{i}'})
    sel['states'].append({'quantityId': named(f'U__{o}(t)'), 'equationId': out['energy']})
    sel['initialValues'][named(f'T__{o}(t)')] = o + '.temperature'
    sel['reconstructions'].append({'quantityId': named(f'm_total__{o}(t)'), 'equationId': f'matter.{o}.total-definition'})
    rows = [(f'V__{o}(t)', o + '.volume', None, None), ('heatDuty', 'solve.Q', data['Q'], 'W')]
    if out['outlet']:
        sel['reconstructions'] += [{'quantityId': named('outletMassFlow(t)'), 'equationId': out['flow']},
                                   {'quantityId': named('gasVolume(t)'), 'equationId': out['gasVolume']},
                                   {'quantityId': named(f'G_outlet__{o}(t)'), 'equationId': f'momentum.{o}.expansion.mass-flux'},
                                   {'quantityId': named(f'l_outlet__{o}(t)'), 'equationId': f'momentum.{o}.expansion.outlet-temperature'},
                                   *({'quantityId': named(str(symbol)), 'equationId': key} for symbol, key in out['interior'])]
        rows += [('dischargeCoefficient', 'solve.Cd', data['Cd'], '1'), ('outletArea', 'solve.A', data['area'], 'm2'),
                 ('exteriorPressure', 'solve.Pext', data['Pext'], 'Pa'), (f'kappa__{o}', 'solve.kappa', data['kappa'], '1')]
    if any(str(v) == 'declaredFlow' for v in quantities.values()):
        rows.append(('declaredFlow', 'solve.W', data.get('W', 1e-5), 'kg/s'))
    for name, key, value, unit in rows:
        sel['parameters'][named(name)] = key if value is None else _datum(model, key, value, unit)
    sel['checks'] = [{'equationId': f'matter.{o}.total', 'scaleDataId': _datum(model, 'scale.mass', 1, 'kg')}]
    model['estudio'] = {'tipo': 'temporal', 'tiempoId': _datum(model, 'solve.tf', data['tf'], 's', 'estudio'), 'metodoSolicitado': data['method'],
                        'muestras': data['samples'], 'rtol': data['rtol'], 'atol': {'cantidad': 1e-13, 'energia': 1e-3}}
    model['motores']['derivedExecution'] = sel
    return model


# --- Independent integration -----------------------------------------------------------------------------------
# Nothing below calls the simulator's equilibrium, bridge, graph or solver. It reads only published constants from the
# data records (saturation pressure, Henry's constant, ideal-gas heat capacity, liquid volumes) and writes its own
# equations: equality of fugacities, ideal gas, rigid volume and internal energy, then the nozzle flow of a perfect gas.

R = 8.314462618
P_STANDARD, T_STANDARD = 1e5, 298.15


class Reference:
    def __init__(self, data, outlet):
        s = package()
        self.records, self.data, self.outlet = s.esp, data, outlet
        self.M = np.array([e.M for e in s.esp])
        self.v = np.array([e.vL for e in s.esp])
        self.guess = None

    @staticmethod
    def _saturation(T):
        """Water vapour pressure of the Henry-constant release, IAPWS G7-04 eq. 4."""
        tau = 1 - T / 647.096
        terms = [(-7.85951783, 1.), (1.84408259, 1.5), (-11.7866497, 3.), (22.6807411, 3.5), (-15.9618719, 4.), (1.80122502, 7.5)]
        return 22.064e6 * np.exp(sum(a * tau**b for a, b in terms) * 647.096 / T)

    def _log_fugacity(self, T, P):
        """ln f of each species in the liquid at unit mole fraction (Pa)."""
        water = self.records[0]
        pure = water.psat[5] * np.exp(self._wagner(T))
        rows = [np.log(pure) + self.v[0] * (P - pure) / (R * T)]
        saturation = self._saturation(T)
        for i in (1, 2):
            A, B, C = self.records[i].henry
            tr = T / 647.096
            constant = saturation * np.exp((A + B * (1 - tr)**.355) / tr + C * tr**-.41 * np.exp(1 - tr))
            rows.append(np.log(constant) + self.v[i] * (P - saturation) / (R * T))
        return np.array(rows)

    def _wagner(self, T):
        a, b, c, d, critical, _ = self.records[0].psat
        powers = {'WagnerPoling': (1., 1.5, 2.5, 5.), 'WagnerMcGarry': (1., 1.5, 3., 6.)}[self.records[0].psat_forma]
        return sum(k * (1 - T / critical)**n for k, n in zip((a, b, c, d), powers)) * critical / T

    def enthalpies(self, T, P):
        """Molar enthalpies in the gas and in the liquid: Gibbs-Helmholtz, derivative by a complex step."""
        gas = np.array([R * sum(a * (T**(k + 1) - T_STANDARD**(k + 1)) / (k + 1) for k, a in enumerate(e.cp)) for e in self.records])
        slope = self._log_fugacity(T + 1e-30j, P).imag / 1e-30
        return gas, gas - R * T**2 * slope

    def state(self, y):
        """T, P, gas amounts of the rigid volume from (masses, U): four equations by Newton's method."""
        from scipy.optimize import root
        total = np.asarray(y[:3]) / self.M

        def parts(z):
            T, gas = z[0] * 300, z[1:] * self.scale
            liquid = total - gas
            volume = self.data['V'] - liquid @ self.v
            return T, gas, liquid, gas.sum() * R * T / volume, volume

        def equations(z):
            T, gas, liquid, P, volume = parts(z)
            hG, hL = self.enthalpies(T, P)
            U = gas @ (hG - R * T) + liquid @ (hL - P * self.v)
            f = np.exp(self._log_fugacity(T, P).real)
            return [*((gas * R * T / volume - liquid / liquid.sum() * f) / f / [1, *(self.scale[1:] / total.sum())]), (U - y[3]) / 1e5]

        if self.guess is None:
            volume = self.data['V'] - total @ self.v
            self.scale = np.array([.0007, total[1], total[2]])
            self.guess = np.array([self.data['T0'] / 300, .7, .99, .99])
        solution = root(equations, self.guess, method='hybr', options={'xtol': 1e-13})
        if max(map(abs, equations(solution.x))) > 1e-8:
            raise RuntimeError('The independent state equations did not converge: ' + solution.message)
        self.guess = solution.x
        T, gas, liquid, P, volume = parts(solution.x)
        return T, P, gas, liquid, volume

    def flow(self, P, density):
        d = self.data
        ratio = d['Pext'] / P
        if ratio >= 1:
            return 0.
        k = d['kappa']
        speed = math.sqrt(2 * k / (k - 1) * P / density * -math.expm1((k - 1) / k * math.log(ratio)))
        return d['Cd'] * d['area'] * density * ratio**(1 / k) * speed

    def rates(self, t, y):
        T, P, gas, _, volume = self.state(y)
        if not self.outlet:
            return [0., 0., 0., self.data['Q']]
        mass = gas * self.M
        W = self.flow(P, mass.sum() / volume)
        hG, _ = self.enthalpies(T, P)
        return [*(-W * mass / mass.sum()), self.data['Q'] - W * (gas @ hG) / mass.sum()]

    def initial(self):
        from scipy.optimize import brentq
        masses = initial_masses(self.data)

        def energy_at(T):
            """U at the declared temperature: the gas amounts follow from the three fugacity equations at fixed T."""
            from scipy.optimize import root
            total = masses / self.M
            scale = np.array([.0007, total[1], total[2]])

            def equations(z):
                gas = z * scale
                liquid = total - gas
                volume = self.data['V'] - liquid @ self.v
                P = gas.sum() * R * T / volume
                f = np.exp(self._log_fugacity(T, P).real)
                return (gas * R * T / volume - liquid / liquid.sum() * f) / f / [1, *(scale[1:] / total.sum())]
            z = root(equations, [.7, .99, .99], method='hybr', options={'xtol': 1e-13}).x
            gas = z * scale
            liquid = total - gas
            P = gas.sum() * R * T / (self.data['V'] - liquid @ self.v)
            hG, hL = self.enthalpies(T, P)
            return gas @ (hG - R * T) + liquid @ (hL - P * self.v), P
        U, P = energy_at(self.data['T0'])
        return np.array([*masses, U]), P

    def integrate(self, times):
        """States, T and P at the times; Radau because the pressure settles in milliseconds."""
        from scipy.integrate import solve_ivp
        y0, P0 = self.initial()
        solution = solve_ivp(self.rates, (0, times[-1]), y0, method='Radau', t_eval=times, rtol=1e-9, atol=[1e-13, 1e-13, 1e-13, 1e-4],
                             first_step=1e-4, max_step=times[-1] / 20)
        if not solution.success:
            raise RuntimeError(solution.message)
        self.guess = None           # the readings start again at the first time, far from the last state
        closures = [self.state(y) for y in solution.y.T]
        return solution.y, np.array([c[0] for c in closures]), np.array([c[1] for c in closures]), P0
