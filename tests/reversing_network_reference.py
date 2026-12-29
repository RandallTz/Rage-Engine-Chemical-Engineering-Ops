"""Independent reference of the reversing liquid network. No Engine import: SI balances written by hand."""
import math

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

PATHS = {'supplyline': ('upper', 'junction'), 'middleline': ('junction', 'middle'), 'drainline': ('junction', 'discharge')}


def path_constants(data, path):
    """Loss coefficient r of dp = r F|F| and inertance L/A."""
    p = data['path'][path]
    area = math.pi * p['diameter']**2 / 4
    return (p['darcy'] * p['length'] / p['diameter'] + p['loss']) / (2 * data['density'] * area**2), p['length'] / area


def heads(data, pressure):
    """Pressure plus rho g z of every fixed place."""
    return {place: pressure[place] + data['density'] * data['gravity'] * data['elevation'][place] for place in pressure}


def signed_flow(drive, r):
    return math.copysign(math.sqrt(abs(drive) / r), drive)


def flows(data, pressure):
    """Flows of the three paths and junction pressure for given end pressures: one monotone scalar equation."""
    head, r = heads(data, pressure), {p: path_constants(data, p)[0] for p in PATHS}
    lift = data['density'] * data['gravity'] * data['elevation']['junction']
    split = lambda h: (signed_flow(head['upper'] - h, r['supplyline']), signed_flow(h - head['middle'], r['middleline']), signed_flow(h - head['discharge'], r['drainline']))
    imbalance = lambda h: split(h)[0] - split(h)[1] - split(h)[2]
    h = brentq(imbalance, min(head.values()), max(head.values()), xtol=1e-10, rtol=1e-15)
    return dict(zip(PATHS, split(h))), h - lift


def steady(data):
    flow, pressure = flows(data, data['pressure'])
    z, g = data['elevation'], data['gravity']
    entering = total = 0.
    for path, (start, end) in PATHS.items():        # enthalpy + g z is conserved along a path; the junction mixes what arrives
        arriving, far = (flow[path], start) if end == 'junction' else (-flow[path], end)
        if arriving > 0:
            entering += arriving * (data['enthalpy'][far] + g * (z[far] - z['junction']))
            total += arriving
    mixed = entering / total
    enthalpy = {}
    for path, (start, end) in PATHS.items():
        source, sink = (start, end) if flow[path] > 0 else (end, start)
        enthalpy[path] = (mixed if source == 'junction' else data['enthalpy'][source]) + g * (z[source] - z[sink])
    return {'flow': flow, 'pressure': pressure, 'junction': mixed, 'path': enthalpy}


def tank_pressure(data, tank, mass):
    return data['surfacePressure'] + data['gravity'] * mass / data['section'][tank]


def tank_rates(data, flow, upper, middle):
    """Rates of the two component masses of each tank; the discharge liquid has no tracer."""
    fraction = {'upper': upper[1] / sum(upper), 'middle': middle[1] / sum(middle), 'discharge': 0.}
    arriving = [(max(flow['supplyline'], 0.), 'upper'), (max(-flow['middleline'], 0.), 'middle'), (max(-flow['drainline'], 0.), 'discharge')]
    fraction['junction'] = sum(f * fraction[p] for f, p in arriving) / sum(f for f, _ in arriving)
    def carried(path):
        f, (start, end) = flow[path], PATHS[path]
        w = fraction[start if f > 0 else end]
        return np.array([f * (1 - w), f * w])
    return -carried('supplyline'), carried('middleline'), fraction['junction']


def dynamic(data, times, inertial):
    pressures = lambda y: {'upper': tank_pressure(data, 'upper', y[0] + y[1]), 'middle': tank_pressure(data, 'middle', y[2] + y[3]), 'discharge': data['pressure']['discharge']}
    r, inertance = ({p: path_constants(data, p)[k] for p in PATHS} for k in (0, 1))
    def solve(y):
        if not inertial:
            return flows(data, pressures(y))
        flow = {'middleline': y[4], 'drainline': y[5], 'supplyline': y[4] + y[5]}
        head = heads(data, pressures(y))
        # dF_s/dt = dF_m/dt + dF_d/dt fixes the junction head.
        loss = {p: r[p] * flow[p] * abs(flow[p]) for p in PATHS}
        top = (head['upper'] - loss['supplyline']) / inertance['supplyline'] + (head['middle'] + loss['middleline']) / inertance['middleline'] + (head['discharge'] + loss['drainline']) / inertance['drainline']
        h = top / sum(1 / x for x in inertance.values())
        return flow, h - data['density'] * data['gravity'] * data['elevation']['junction']
    def rhs(_, y):
        flow, pressure = solve(y)
        arriving = max(flow['supplyline'], 0.) + max(-flow['middleline'], 0.) + max(-flow['drainline'], 0.)
        a, b, _ = tank_rates(data, flow, y[:2], y[2:4]) if arriving else (np.zeros(2), np.zeros(2), 0.)
        rates = [*a, *b]
        if inertial:
            head, h = heads(data, pressures(y)), pressure + data['density'] * data['gravity'] * data['elevation']['junction']
            rates += [(h - head[end] - r[p] * flow[p] * abs(flow[p])) / inertance[p] for p, end in (('middleline', 'middle'), ('drainline', 'discharge'))]
        return rates
    start = [*data['mass']['upper'], *data['mass']['middle']] + ([data['flow0']['middleline'], data['flow0']['drainline']] if inertial else [])
    run = solve_ivp(rhs, (0, times[-1]), start, method='DOP853', t_eval=times, rtol=1e-11, atol=1e-12, max_step=.05)
    assert run.success, run.message
    solved = [solve(y) for y in run.y.T]
    return {'mass': run.y[:4], 'flow': {p: np.array([f[p] for f, _ in solved]) for p in PATHS}, 'pressure': np.array([p for _, p in solved])}


def turning_time(times, flow):
    """First time the flow changes sign (linear between samples)."""
    k = int(np.flatnonzero(np.diff(np.sign(flow)))[0])
    return times[k] - flow[k] * (times[k + 1] - times[k]) / (flow[k + 1] - flow[k])
