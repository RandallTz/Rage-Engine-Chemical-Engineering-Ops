"""Independent references of the liquid network: textbook formulas and SciPy only, no engine import.

Steady: Bernoulli with losses. Two parallel quadratic branches with equal end pressures share the
flow in the fixed ratio 1/sqrt(r), so the network collapses to one quadratic for the pump flow and
the tank level follows from the drain. Dynamic: separate `solve_ivp` integrations (Radau).
"""
import math

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import fsolve

PATHS = ('feedline', 'valveline', 'bypass', 'drainline')
ENDS = {'feedline': ('supply', 'junction'), 'valveline': ('junction', 'tank'), 'bypass': ('junction', 'tank'), 'drainline': ('tank', 'discharge')}


def resistance(data, path):
    """r in loss = r F^2 [Pa s2/kg2]: Darcy-Weisbach plus local loss; the valve coefficient is K_open/x^2."""
    p = data['path'][path]
    area = math.pi * p['diameter']**2 / 4
    local = p['loss'] / data['valve']['opening']**2 if path == data['valve']['path'] else p['loss']
    return (p['darcy'] * p['length'] / p['diameter'] + local) / (2 * data['density'] * area**2)


def inertance(data, path):
    p = data['path'][path]
    return p['length'] / (math.pi * p['diameter']**2 / 4)


def rise(data, flow):
    pump = data['pump']
    return pump['shutoff'] - pump['linear'] * flow - pump['quadratic'] * flow**2


def weight(data, path):
    """rho g (z_out - z_in) [Pa]."""
    a, b = ENDS[path]
    return data['density'] * data['gravity'] * (data['elevation'][b] - data['elevation'][a])


def tank_pressure(data, mass):
    return data['surfacePressure'] + data['gravity'] * mass / data['section']


def steady(data):
    """Closed form: F1^2 (r1 + rp + q) + F1 l + c = 0 coupled to the drain through the tank mass."""
    r = {path: resistance(data, path) for path in PATHS}
    parallel = 1 / (1 / math.sqrt(r['valveline']) + 1 / math.sqrt(r['bypass']))**2
    pump = data['pump']
    # Pressures eliminated around supply -> tank -> discharge: every path carries the same total flow.
    a = pump['quadratic'] + r['feedline'] + parallel + r['drainline']
    c = data['supplyPressure'] - data['dischargePressure'] + pump['shutoff'] - weight(data, 'feedline') - weight(data, 'valveline') - weight(data, 'drainline')
    flow = (-pump['linear'] + math.sqrt(pump['linear']**2 + 4 * a * c)) / (2 * a)
    drop = parallel * flow**2
    tank = data['dischargePressure'] + weight(data, 'drainline') + r['drainline'] * flow**2
    return {'feedline': flow, 'valveline': math.sqrt(drop / r['valveline']), 'bypass': math.sqrt(drop / r['bypass']), 'drainline': flow,
            'junction': tank + weight(data, 'valveline') + drop, 'mass': (tank - data['surfacePressure']) * data['section'] / data['gravity']}


def residuals(data, flows, junction, mass):
    """Net pressure (L/A) dF/dt of each path."""
    tank = tank_pressure(data, mass)
    pressure = {'supply': data['supplyPressure'], 'junction': junction, 'tank': tank, 'discharge': data['dischargePressure']}
    return [pressure[ENDS[path][0]] - pressure[ENDS[path][1]] + (rise(data, flow) if path == data['pump']['path'] else 0.)
            - resistance(data, path) * flow * abs(flow) - weight(data, path) for path, flow in zip(PATHS, flows)]


def steady_fsolve(data, guess=(2., 1., 1., 2., 1.2, 1.)):
    def f(x):
        net = residuals(data, x[:4], x[4] * 1e5, x[5] * 100)
        return [*(v / 1e4 for v in net), x[0] - x[1] - x[2], x[1] + x[2] - x[3]]
    x, info, flag, message = fsolve(f, guess, xtol=1e-13, full_output=True)
    if flag != 1:
        raise ArithmeticError(message)
    return {**dict(zip(PATHS, x[:4])), 'junction': x[4] * 1e5, 'mass': x[5] * 100}


def quasi_steady_flows(data, mass, guess=None):
    """Flows and junction pressure at one tank mass, by a separate root search."""
    def f(x):
        return [*(v / 1e4 for v in residuals(data, x[:4], x[4] * 1e5, mass)), x[0] - x[1] - x[2]]
    x, _, flag, message = fsolve(f, guess if guess is not None else (2., 1., 1., 2., 1.2), xtol=1e-13, full_output=True)
    if flag != 1:
        raise ArithmeticError(message)
    return x


def quasi_steady(data, times):
    def rhs(t, y):
        x = quasi_steady_flows(data, y[0])
        return [x[1] + x[2] - x[3]]
    run = solve_ivp(rhs, (0, times[-1]), [data['mass0']], method='Radau', t_eval=times, rtol=1e-10, atol=1e-10)
    flows = np.array([quasi_steady_flows(data, m) for m in run.y[0]])
    return {'mass': run.y[0], **{path: flows[:, i] for i, path in enumerate(PATHS)}, 'junction': flows[:, 4] * 1e5}


def inertial(data, times, initial):
    """Radau on (m, F_valve, F_bypass, F_drain); the junction pressure solves the inertial flow split."""
    I = {path: inertance(data, path) for path in PATHS}
    def split(y):
        m, a, b, d = y
        # dF1 = dFa + dFb with each rate linear in the junction pressure.
        base = residuals(data, (a + b, a, b, d), 0., m)
        slope = 1 / I['feedline'] + 1 / I['valveline'] + 1 / I['bypass']
        p = (base[0] / I['feedline'] - base[1] / I['valveline'] - base[2] / I['bypass']) / slope
        return p, residuals(data, (a + b, a, b, d), p, m)
    def rhs(t, y):
        _, net = split(y)
        return [y[1] + y[2] - y[3], net[1] / I['valveline'], net[2] / I['bypass'], net[3] / I['drainline']]
    run = solve_ivp(rhs, (0, times[-1]), initial, method='Radau', t_eval=times, rtol=1e-10, atol=1e-10)
    m, a, b, d = run.y
    return {'mass': m, 'feedline': a + b, 'valveline': a, 'bypass': b, 'drainline': d, 'junction': np.array([split(y)[0] for y in run.y.T])}
