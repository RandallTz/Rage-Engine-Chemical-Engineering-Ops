"""Independent reference of one reacting phase of the cubic EOS packages (F8b, derived kinetics).

Peng-Robinson and PSRK over any number of species, written in floating point from the published equations: textbook closed-form
ln phi_i, UNIFAC with the combinatorial part in the form 1 - V + ln V - 5 q (1 - V/F + ln(V/F)). Only parameters are read from the
package (T_c, P_c, omega or Mathias-Copeman constants, PSRK groups) and from the thermo and chemicals tables (PSRK
interactions, Poling cp, formation data). Enthalpies are temperature differences of the potentials, never the package's
caloric expressions, and the chemical equilibrium is a scalar root in the extent of one reaction.
"""

import math

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

R, T0, P0 = 8.314462618, 298.15, 1e5


MATHEMATICAL = {'substitution', 'add_to_both_sides', 'volume_integration', 'divergence_theorem', 'differentiate', 'isolate', 'expand',
                'factor', 'combine', 'collect'}


def deduction_premises(model):
    """What the selected rows rest on, over the replayed graph: (premises of each state row in order, the further premises of the
    selected reconstructions and every other declared relation, the assumptions that are true in each recorded journal). A premise is any ancestor that is not a mathematical operation on other equations, or an
    operation that carries an assumption of its own; it is named by its id, and a relation declared in the workbench by its equation."""
    from core.balances import energy_derivation as energy, material_derivation as material
    from core.modelo.equation_workbench import build
    from core.modelo.operation_journal import replay
    from core.termodinamica import derivation as thermodynamics
    nodes, selection = build(model).graph.nodes, model['motores']['derivedExecution']

    def premises(row):
        seen, pending = set(), [row['equationId']]
        while pending:
            key = pending.pop()
            if key not in seen:
                seen.add(key)
                pending += nodes[key].inputs
        return {str(nodes[k].equation) if k.startswith('operation.') else k for k in seen
                if not nodes[k].inputs or nodes[k].rule not in MATHEMATICAL or nodes[k].assumptions and not k.startswith('operation.')}
    rows = [premises(row) for row in selection['states']]
    # a declared relation closes its left-hand quantity wherever that appears, without being an ancestor of a selected row
    relations = {str(node.equation) for key, node in nodes.items() if key.startswith('operation.') and node.rule not in MATHEMATICAL}
    further = relations.union(*map(premises, selection['reconstructions'])) - set().union(*rows)
    owner, journals = model['volumenes'][0]['id'], {}
    for name, module in (('material', material), ('energy', energy), ('thermodynamic', thermodynamics)):
        entry = model['motores'][name + 'Derivation']['volumes'][owner]
        state = material.replay_volume(entry)[-1] if module is material else replay(entry, module.fundamental, module.normalize)[-1]
        journals[name] = {k for k, v in state.items() if v is True}
    return rows, further, journals


def matter_premises(owner, c, *names):
    """Local mass law of component c, its volume definitions and theorems, and a boundary closed outside the declared streams."""
    return {f'matter.{owner}.{c}.{name}' for name in ('local', 'inventory', 'generation', 'consumption', 'partition', 'reynolds', 'gauss',
                                                      'closed', *names)}


def energy_premises(owner, *names):
    """Local energy law, its definitions and theorems, and the four neglected terms; no energy through the rest of the boundary."""
    return {f'energy.{owner}.{name}' for name in (
        'local', 'specific-definition', 'stress-definition', 'inventory-definition', 'reynolds', 'gauss', 'rate-heat', 'partition-0',
        'remainder-0', 'kinetic-condition', 'sinTrabajoViscoso.condition', 'sinFuerzasVolumen.condition', 'sinFuenteVolumetrica.condition',
        *names)}


FIXED = ('fixed-boundary', 'partition-1', 'remainder-1')
UNIFORM_PRESSURE = ('uniform-pressure', 'uniform-pressure-work', 'volume-transport')
ISOBARIC = (*UNIFORM_PRESSURE, 'enthalpy-definition', 'enthalpy-inventory', 'prescribed-pressure')
NEGLECTED = {'separarPresion', 'sinCinetica', 'sinTrabajoViscoso', 'sinFuerzasVolumen', 'sinFuenteVolumetrica', 'uniforme'}


class ReactingPhase:
    def __init__(self, package, kind, anchor='gas'):
        """package: a `PaqueteEOS`, read for parameters only; kind: 'liquid' or 'vapor'."""
        import chemicals
        from chemicals import heat_capacity, reaction
        eos = package._eos(range(len(package.especies)))
        self.cas, self.kind, self.psrk = package.especies, kind, package.id == 'psrk-unifac'
        self.Tc, self.Pc = np.array(eos.Tc), np.array(eos.Pc)
        rows = [heat_capacity.Cp_data_Poling.loc[c] for c in self.cas]
        self.cp = np.array([[float(r[k]) for k in ('a0', 'a1', 'a2', 'a3', 'a4')] for r in rows])
        if self.psrk:
            import thermo.unifac as tu
            tu.load_unifac_ip()
            third = 2 ** (1 / 3) - 1
            self.oa, self.ob = 1 / (9 * third), third / 3
            self.mc = np.array(eos.mc)
            self.A1 = -math.log(21 / 11)
            groups = [eos.gE.asignaciones[c] for c in self.cas]
            keys = sorted({k for g in groups for k in g})
            self.nu = np.array([[g.get(k, 0) for k in keys] for g in groups], dtype=float)
            self.Rk, self.Qk = (np.array([getattr(tu.PSRKSG[k], a) for k in keys]) for a in ('R', 'Q'))
            main = [tu.PSRKSG[k].main_group_id for k in keys]
            table = [[(0, 0, 0) if a == b else tu.PSRKIP[a][b] for b in main] for a in main]
            self.abc = np.moveaxis(np.array(table, dtype=float), 2, 0)
        else:
            eta = 1 / (1 + np.cbrt(4 - 2 * 2 ** .5) + np.cbrt(4 + 2 * 2 ** .5))
            self.oa, self.ob = (40 * eta + 8) / (49 - 37 * eta), eta / (eta + 3)
            w = np.array(eos.omega)
            self.m = np.where(w > 0.491, 0.379642 + 1.48503 * w - 0.164423 * w ** 2 + 0.016666 * w ** 3,
                              0.37464 + 1.54226 * w - 0.26992 * w ** 2)
        self.b = self.ob * R * self.Tc / self.Pc
        # formation shift: ideal-gas data, or the shift that gives the tabulated pure liquid at 298.15 K and 1 bar
        if anchor == 'gas':
            self.Hf, self.S0 = (np.array([f(c) for c in self.cas]) for f in (reaction.Hfg, reaction.S0g))
        else:
            self.Hf, self.S0 = np.zeros(len(self.cas)), np.zeros(len(self.cas))
            shift = []
            for i, c in enumerate(self.cas):
                pure = lambda T: self.pure_liquid(i, T, P0)
                s = -(pure(T0 + 1e-2) - pure(T0 - 1e-2)) / 2e-2
                shift.append((reaction.Hfl(c) - (pure(T0) + T0 * s), reaction.S0l(c) - s))
            self.Hf, self.S0 = np.array(shift).T

    # --- fugacities ------------------------------------------------------------------------------------------
    def _lngamma(self, T, x):
        r, q = self.nu @ self.Rk, self.nu @ self.Qk
        psi = np.exp(-(self.abc[0] + self.abc[1] * T + self.abc[2] * T * T) / T)

        def group(X):
            theta = self.Qk * X / (self.Qk @ X)
            S = psi.T @ theta
            return self.Qk * (1 - np.log(S) - psi @ (theta / S))
        V, F = r / (x @ r), q / (x @ q)
        mixture = group(x @ self.nu)
        residual = np.array([row @ (mixture - group(row)) for row in self.nu])
        return 1 - V + np.log(V) - 5 * q * (1 - V / F + np.log(V / F)) + residual

    def fugacity(self, T, P, x, kind=None):
        """(ln phi_i, Z) on the smallest (liquid) or largest (vapour) root."""
        b = x @ self.b
        B = b * P / (R * T)
        if self.psrk:
            t = 1 - np.sqrt(T / self.Tc)
            c1, c2, c3 = self.mc.T
            root = 1 + c1 * t + np.where(T < self.Tc, c2 * t ** 2 + c3 * t ** 3, 0)
            own = self.oa * R * self.Tc ** 2 / (self.Pc * self.b * T) * root ** 2
            lng = self._lngamma(T, x)
            alpha = x @ own + (x @ lng + x @ np.log(b / self.b)) / self.A1
            partial = own + (lng + np.log(b / self.b) + self.b / b - 1) / self.A1
            coefficients = [1, -1, alpha * B - B - B * B, -alpha * B * B]
        else:
            root = np.sqrt(self.oa / self.Pc) * R * self.Tc * (1 + self.m * (1 - np.sqrt(T / self.Tc)))
            a = (x @ root) ** 2
            A = a * P / (R * T) ** 2
            coefficients = [1, B - 1, A - 3 * B * B - 2 * B, B ** 3 + B * B - A * B]
        real = [z.real for z in np.roots(coefficients) if abs(z.imag) < 1e-9 and z.real > B]
        Z = min(real) if (kind or self.kind) == 'liquid' else max(real)
        for _ in range(3):
            Z -= np.polyval(coefficients, Z) / np.polyval(np.polyder(coefficients), Z)
        if self.psrk:
            return self.b / b * (Z - 1) - math.log(Z - B) - partial * math.log(1 + B / Z), Z
        s2 = math.sqrt(2)
        return (self.b / b * (Z - 1) - math.log(Z - B) - A / (2 * s2 * B) * (2 * root / math.sqrt(a) - self.b / b)
                * math.log((Z + (1 + s2) * B) / (Z + (1 - s2) * B))), Z

    # --- potentials ------------------------------------------------------------------------------------------
    def standard(self, T):
        """mu_i^0(T): ideal gas at P0 with h = s = 0 at 298.15 K, plus the formation shift."""
        k = np.arange(1, 5)
        h = R * (self.cp[:, 0] * (T - T0) + (self.cp[:, 1:] * (T ** (k + 1) - T0 ** (k + 1)) / (k + 1)).sum(axis=1))
        s = R * (self.cp[:, 0] * math.log(T / T0) + (self.cp[:, 1:] * (T ** k - T0 ** k) / k).sum(axis=1))
        return h - T * s + self.Hf - T * self.S0

    def mu(self, T, P, n):
        x = n / n.sum()
        return self.standard(T) + R * T * (np.log(x * P / P0) + self.fugacity(T, P, x)[0])

    def pure_liquid(self, i, T, P):
        x = np.zeros(len(self.cas))
        x[i] = 1
        with np.errstate(divide='ignore', invalid='ignore'):
            part = ReactingPhase.__new__(ReactingPhase)
            part.__dict__.update(self.__dict__)
            part.Tc, part.Pc, part.b, part.cp = self.Tc[[i]], self.Pc[[i]], self.b[[i]], self.cp[[i]]
            part.Hf, part.S0 = self.Hf[[i]], self.S0[[i]]
            if self.psrk:
                part.mc, part.nu = self.mc[[i]], self.nu[[i]]
            else:
                part.m = self.m[[i]]
        one = np.array([1.0])
        return float(part.standard(T)[0] + R * T * (math.log(P / P0) + part.fugacity(T, P, one, 'liquid')[0][0]))

    def enthalpies(self, T, P, n, dT=2e-2):
        """h_i = -T^2 d(mu_i/T)/dT by fourth-order differences."""
        g = lambda t: self.mu(t, P, n) / t
        return -T * T * (8 * (g(T + dT) - g(T - dT)) - g(T + 2 * dT) + g(T - 2 * dT)) / (12 * dT)

    def volume(self, T, P, n):
        N = n.sum()
        return self.fugacity(T, P, n / N)[1] * N * R * T / P

    def internal_energy(self, T, P, n):
        present = np.maximum(n, 1e-30)
        return float(n @ self.enthalpies(T, P, present)) - P * self.volume(T, P, present)

    # --- one reaction ----------------------------------------------------------------------------------------
    def equilibrium(self, nu, n0, T, P):
        """Amounts of the single-phase chemical equilibrium of one reaction, a scalar root in the extent."""
        nu, n0 = np.asarray(nu, dtype=float), np.asarray(n0, dtype=float)
        lo = max(-a / v for a, v in zip(n0, nu) if v > 0)
        hi = min(-a / v for a, v in zip(n0, nu) if v < 0)
        gap = 1e-13 * (hi - lo)
        xi = brentq(lambda q: float(nu @ self.mu(T, P, n0 + q * nu)), lo + gap, hi - gap, xtol=1e-15, rtol=1e-14)
        return n0 + xi * nu

    def batch(self, data, times, nu, rtol=1e-9, isobaric=False):
        """DOP853 of the jacketed one-phase batch reactor with forward and reverse mass-action rates at a prescribed pressure:
        dn/dt = nu r V, dU/dt = UA (Tj - T), T from U(T, P, n), at the declared V; isobaric: dH/dt = UA (Tj - T), T from
        H(T, P, n), with V = V(T, P, n) of the equation of state. Returns (states, temperatures)."""
        P, nu, last = data['P'], np.asarray(nu, dtype=float), [data['T0']]

        def energy(T, n):
            return float(n @ self.enthalpies(T, P, n)) if isobaric else self.internal_energy(T, P, n)

        def temperature(y):
            f = lambda T: energy(T, y[:4]) - y[4]
            T = last[0]
            for k in range(40):                                  # chord iterations on the last difference slope
                if k % 8 == 0 and (k or len(last) == 1):
                    last[1:] = [(f(T + 1e-2) - f(T - 1e-2)) / 2e-2]
                step = f(T) / last[1]
                T -= step
                if abs(step) < 2e-8:                             # the differences in U carry about 3e-9 K of noise
                    last[0] = T
                    return T
            raise ArithmeticError('The reference temperature did not converge.')

        def rhs(t, y):
            T = temperature(y)
            V = self.volume(T, P, y[:4]) if isobaric else data['V']
            c = y[:4] / V
            k = lambda name, E: data[name] * math.exp(-data[E] / R * (1 / T - 1 / data['Tref']))
            rate = k('kf', 'E') * np.prod(c ** np.maximum(-nu, 0)) - k('kr', 'Er') * np.prod(c ** np.maximum(nu, 0))
            return [*(nu * rate * V), data['UA'] * (data['Tj'] - T)]
        n0 = np.asarray(data['n0'], dtype=float)
        start = [*n0, energy(data['T0'], n0)]
        sol = solve_ivp(rhs, (0, times[-1]), start, method='DOP853', rtol=rtol, atol=[1e-12] * 4 + [1e-6], t_eval=times)
        return sol.y, np.array([temperature(y) for y in sol.y.T])

    def steady_train(self, data, count, nu, masses):
        """Liquid reactors in series at rest, stage by stage: component balances, dH/dt = 0 with a jacket, and an outlet pipe whose
        loss balances the liquid head. The molar production X of a stage is a scalar root; T, holdup and density follow from it.
        Returns [(amounts, T)]."""
        P, F, nu = data['P'], data['feed'], np.asarray(nu, dtype=float)
        inlet = np.asarray(data['zF'], dtype=float)
        inlet = F * inlet / (inlet @ masses)
        entering = lambda T, flows: float(flows @ self.enthalpies(T, P, np.maximum(flows, 1e-30)))
        H, rows = entering(data['TF'], inlet), []
        for _ in range(count):
            def stage(X):
                outlet = inlet + nu * X
                T = brentq(lambda t: H + data['UA'] * (data['Tj'] - t) - entering(t, outlet), 330.0, 450.0, xtol=1e-9)
                v = self.volume(T, P, outlet) / outlet.sum()                    # molar volume of the liquid
                rho = float(outlet @ masses) / outlet.sum() / v
                mass = data['area'] / data['g'] * (data['Pout'] - P + data['loss'] * F ** 2 / (2 * rho * data['pipeArea'] ** 2))
                return mass / F * outlet, T, mass / rho

            def balance(X):
                n, T, V = stage(X)
                k = lambda name, E: data[name] * math.exp(-data[E] / R * (1 / T - 1 / data['Tref']))
                return (k('kf', 'E') * n[0] * n[1] - k('kr', 'Er') * n[2] * n[3]) / V - X
            X = brentq(balance, 0.0, inlet[:2].min() * (1 - 1e-9), xtol=1e-15, rtol=1e-14)
            n, T, _ = stage(X)
            rows.append((n, T))
            inlet = inlet + nu * X
            H = entering(T, inlet)
        return rows
