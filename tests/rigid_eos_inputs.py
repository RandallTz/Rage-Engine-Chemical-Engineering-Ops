"""Rigid reaction regions closed by the Peng-Robinson package (F5): recorded Models and independent references.

The Model records the residual Helmholtz energy A_res(T, V, n) of the package as one constitutive relation. Its partial
derivatives are taken by the shared operation `state_derivative`, and mu_i = mu_i0(T) + R T ln(n_i R T/(V P0)) + dA_res/dn_i and
P = n R T/V - dA_res/dV become explicit by substitution. The references below know only the pressure equation of
Peng and Robinson (1976) and integrate it: A_res = int_V^inf (P - n R T/V') dV', in mpmath, without the closed form."""
import copy
import math

import mpmath as mp
import sympy as sp

import equilibrium_reaction_liquid_inputs as L
from core import mezclas_datos as data
from core.compilador.derived_graph import source_signature
from core.modelo import leer_modelo_comun
from core.termodinamica import derived_bridge as bridge
from derived_closure_inputs import _datum

PACKAGE = 'peng-robinson-vdw1f'
FAMILY = 'thermodynamics'
SYMBOLS = (('attraction', 'J*m^3/mol^2', 'ac'), ('coVolume', 'm^3/mol', 'b'), ('alphaSlope', '1', 'm'), ('criticalTemperature', 'K', 'Tc'))


class Record:
    """The recorded thermodynamic rows of one region; `potential` is the hook of `thermal_author`."""

    def __init__(self, owner, count, attraction_factor='1'):
        self.owner, self.count, self.factor = owner, count, attraction_factor
        self.ids, self.closed = {}, None

    def _state(self, a):
        t = sp.Symbol('t', real=True)
        f = lambda name: sp.Function(name + '__' + self.owner)(t)
        self.T, self.V, self.P = f('T'), f('V'), f('P')
        self.n = [f('n_' + str(i)) for i in range(1, self.count + 1)]
        return a.quantity(self.T), a.quantity(self.V), [a.quantity(x) for x in self.n]

    def _residual(self, a):
        T, V, n = self._state(a)
        species = range(1, self.count + 1)
        for name, unit, _ in SYMBOLS:
            for i in species:
                a.append('declare_symbol', name=name + str(i), unit=unit)
        t = a.quantity(sp.Symbol('t', real=True))
        root_unit = 'J^0.5*m^1.5'
        declared = [('mixtureCoVolume', 'm^3'), ('mixtureAttractionRoot', root_unit), *(('attractionRoot' + str(i), root_unit + '/mol') for i in species)]
        for name, unit in declared:
            a.append('declare_function', family=FAMILY, name=name, unit=unit, dependencies=[t])
        f = lambda name: sp.Function(name)(sp.Symbol('t', real=True))
        define = lambda name, right, reason: a.relation(name, right, reason, FAMILY, 'definition')
        volume = define('mixtureCoVolume', '+'.join(f'coVolume{i}*{x}' for i, x in zip(species, n)), 'Linear mixing rule of the co-volume')
        attraction = define('mixtureAttractionRoot', '+'.join(f'{x}*attractionRoot{i}' for i, x in zip(species, n)),
                            'Van der Waals mixing with k_ij = 0: sum_ij n_i n_j sqrt(a_i a_j) is the square of sum_i n_i sqrt(a_i)')
        for i in species:
            root = define(f'attractionRoot{i}', f'sqrt(attraction{i})*(1+alphaSlope{i}*(1-sqrt({T}/criticalTemperature{i})))',
                          'Square root of the attraction parameter a_i(T) with the alpha function of Peng and Robinson')
            attraction = a.substitute(attraction, root, f('attractionRoot' + str(i)), FAMILY)
        a.append('declare_function', family=FAMILY, name='residualHelmholtz', unit='J', dependencies=[T, V, *n])
        current = a.relation('residualHelmholtz', f'-gasConstant*{T}*({"+".join(n)})*log(1-mixtureCoVolume/{V})'
                             f'-{self.factor}*mixtureAttractionRoot^2/(2*sqrt(2)*mixtureCoVolume)'
                             f'*log(({V}+(1+sqrt(2))*mixtureCoVolume)/({V}+(1-sqrt(2))*mixtureCoVolume))',
                             'Residual Helmholtz energy of the Peng-Robinson equation, relative to the ideal gas at the same T, V and n', FAMILY, 'constitutive')
        for relation, name in ((attraction, 'mixtureAttractionRoot'), (volume, 'mixtureCoVolume')):
            current = a.substitute(current, relation, f(name), FAMILY)
        self.ids['residual'] = current

    def slope(self, a, variable):
        """(dA_res/dq) with every other coordinate held, as an explicit row."""
        if 'residual' not in self.ids:
            self._residual(a)
        coordinates = [self.T, self.V, *self.n]
        return a.append('state_derivative', FAMILY, sources=[self.ids['residual']], symbol=a.quantity(variable),
                        held=[a.quantity(x) for x in coordinates if x != variable],
                        reason='The residual Helmholtz energy is a function of the independent T, V and amounts')

    def potential(self, a, i, mu):
        slope = self.slope(a, self._species(a, i))
        t = sp.Symbol('t', real=True)
        a.append('declare_function', family=FAMILY, name='standardPotential' + str(i), unit='J/mol', dependencies=[a.quantity(t)])
        T, V, n = self._state(a)
        derivative = a.result.graph.nodes[slope].equation.lhs
        relation = a.relation(a.quantity(mu), f'standardPotential{i}+gasConstant*{T}*log({n[i - 1]}*gasConstant*{T}/({V}*standardPressure))+{a.quantity(derivative)}',
                              'Chemical potential dA/dn_i at fixed T and V: ideal gas at the partial pressure n_i R T/V and the residual part; formation-anchored', FAMILY, 'constitutive')
        self.ids['mu' + str(i)] = a.substitute(relation, slope, derivative, FAMILY)
        return self.ids['mu' + str(i)]

    def _species(self, a, i):
        self._state(a)
        return self.n[i - 1]

    def pressure(self, a):
        slope = self.slope(a, self._species(a, 1) and self.V)
        T, V, n = self._state(a)
        derivative = a.result.graph.nodes[slope].equation.lhs
        relation = a.relation(a.quantity(self.P), f'({"+".join(n)})*gasConstant*{T}/{V}-{a.quantity(derivative)}',
                              'Pressure -dA/dV at fixed T and n: ideal-gas and residual parts', FAMILY, 'constitutive')
        self.ids['pressure'] = a.substitute(relation, slope, derivative, FAMILY)
        return self.ids['pressure']


def author(species, nu, reference, phase, volume, energy, temperature_box, extent_box, seed, *, with_pressure=True, factor='1',
           data_edit=None, package=PACKAGE, **options):
    """(model, recorded ids) of a closed, adiabatic, rigid region of one Peng-Robinson phase."""
    owner = 'region'
    record = Record(owner, len(species), factor)
    model = L.thermal_author(owner, species, nu, reference, package, phase, 'gas', 1e5, energy, temperature_box, extent_box, seed,
                             rigid=True, rigid_volume=volume, potential=record.potential, **options)
    model = copy.deepcopy(model)
    a = L._SharedAuthor(model); a.definition = copy.deepcopy(model['motores']['equationWorkbench']); a.refresh()
    if with_pressure:
        record.pressure(a)
    model['motores']['equationWorkbench'] = a.definition
    parameters = model['motores']['derivedExecution']['parameters']
    eos = bridge._system(PACKAGE, species).full
    for name, unit, key in SYMBOLS:
        for i, value in enumerate(getattr(eos, key), 1):
            parameters[name + str(i)] = _datum(model, name + str(i), (data_edit or (lambda k, v: v))(name + str(i), float(value)), unit)
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
    return leer_modelo_comun(model), record.ids


# --- independent references (mpmath) ------------------------------------------------------------------------
class PengRobinson:
    """The Peng-Robinson pressure equation and its integral, from a_c, b, m and T_c of each species."""

    def __init__(self, species, kij=None, number=lambda v: mp.mpf(repr(float(v))), R=L.R):
        self.species, self.R = species, R
        eos = bridge._system(PACKAGE, species).full
        exact = lambda values: [number(v) for v in values]
        self.b, self.ac, self.m, self.Tc = map(exact, (eos.b, eos.ac, eos.m, eos.Tc))
        self.k = kij or [[0] * len(species) for _ in species]

    def mixture(self, T, n):
        a = [ac * (1 + m * (1 - mp.sqrt(T / Tc))) ** 2 for ac, m, Tc in zip(self.ac, self.m, self.Tc)]
        pairs = range(len(n))
        return (mp.fsum(x * b for x, b in zip(n, self.b)),
                mp.fsum(n[i] * n[j] * (1 - mp.mpf(self.k[i][j])) * mp.sqrt(a[i] * a[j]) for i in pairs for j in pairs))

    def pressure(self, T, V, n):
        B, D = self.mixture(T, n)
        return mp.fsum(n) * self.R * T / (V - B) - D / (V * (V + B) + B * (V - B))

    def residual(self, T, V, n):
        """A_res = int_V^inf (P - n R T/V') dV' = int_0^(1/V) (P - n R T u)/u^2 du, where u = 1/V' removes the common u^2."""
        B, D = self.mixture(T, n)
        N = mp.fsum(n)
        return mp.quad(lambda u: N * self.R * T * B / (1 - B * u) - D / (1 + 2 * B * u - (B * u) ** 2), [0, 1 / V], method='gauss-legendre')

    def potential(self, T, V, n):
        """Total Helmholtz energy, with the ideal gas of the published cp, Hf and S0 at the partial pressures."""
        ideal = mp.fsum(x * (L.gas_potential(c, T, x * L.R * T / V, mp.mpf(1)) - L.R * T) for c, x in zip(self.species, n))
        return ideal + self.residual(T, V, n)

    def energy_entropy(self, T, V, n):
        S = -mp.diff(lambda t: self.potential(t, V, n), T)
        return self.potential(T, V, n) + T * S, S

    def temperature(self, U, V, n, guess):
        return mp.findroot(lambda t: (self.energy_entropy(t, V, n)[0] - U) / 10000, (mp.mpf(guess) - 1, mp.mpf(guess) + 1), solver='secant',
                           tol=mp.mpf(10) ** (-mp.mp.dps), verify=False)


def entropy_maximum(species, nu, feed, V, feed_temperature, guess, digits=30):
    """(xi, T, P, S(xi)) of the largest entropy of the closed, adiabatic, rigid region: no chemical potential is used."""
    with mp.workdps(digits):
        eos = PengRobinson(species)
        V = mp.mpf(repr(float(V)))
        n0 = [mp.mpf(repr(float(x))) for x in feed]
        # An absent species contributes nothing to U: the feed energy is that of the species present.
        present = [i for i, x in enumerate(n0) if x > 0]
        part = PengRobinson([species[i] for i in present])
        U = part.energy_entropy(mp.mpf(repr(float(feed_temperature))), V, [n0[i] for i in present])[0]

        def entropy(xi):
            n = [a + v * xi for a, v in zip(n0, nu)]
            return eos.energy_entropy(eos.temperature(U, V, n, guess[1]), V, n)[1]
        step = mp.mpf('1e-6')
        slope = lambda xi: (8 * (entropy(xi + step) - entropy(xi - step)) - entropy(xi + 2 * step) + entropy(xi - 2 * step)) / (12 * step)
        x0, x1 = mp.mpf(repr(guess[0])) - mp.mpf('1e-3'), mp.mpf(repr(guess[0])) + mp.mpf('1e-3')
        xi = mp.findroot(slope, (x0, x1), solver='secant', tol=mp.mpf('1e-18'), verify=False)
        n = [a + v * xi for a, v in zip(n0, nu)]
        T = eos.temperature(U, V, n, guess[1])
        return xi, T, eos.pressure(T, V, n), entropy
