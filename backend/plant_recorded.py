"""What a published unit says about its own steady state, read from its recorded deduction and never written here.

- `outlet`: the momentum equation of the outlet path as a function of the flow, the density and the liquid volume.
- `valve`: the pressure drop of the control valve of a splitter, from its recorded relation.
- `Reactor`: the zero-accumulation system of one published reactor, solved for the liquid that enters it.

`backend/plant_steady.py` uses them to follow a drawn plant before the Engine solves it.
"""
import functools
import math

import numpy as np

from backend.plant_units import FEED, OUTFLOW, flowsheet_of
from core.modelo import published_templates as library
from core.termodinamica import derived_bridge as bridge


def _catalogue(identity, version):
    from core.mathematics.dimensions import catalog
    from core.modelo.equation_workbench import build
    model = library.install(identity, version)['model']
    replayed, selection = build(model), model['motores']['derivedExecution']
    return replayed, {**catalog(replayed.graph, replayed.units), **replayed.introduced}, selection


def _function(expression, names, quantities, selection):
    """f(data, *values): a recorded expression of the liquid; `names` gives each value the start of the name of its function."""
    import sympy as sp
    atoms = lambda start: [q for q in expression.atoms(sp.core.function.AppliedUndef) if q.func.__name__.startswith(start)]
    volume = sp.Symbol('v', positive=True)
    places = {'phase_v__': None, 'phase_M__': None}
    for start in places:
        found = atoms(start)
        if len(found) != 1:
            raise ValueError(f'The recorded equation does not depend on one {start} as expected.')
        places[start] = found[0]
    values = [sp.Symbol('x_' + str(i), real=True) for i in range(len(names))]
    replace = {places['phase_v__']: volume * places['phase_M__']}
    for name, value in zip(names, values):
        replace.update({q: value for q in atoms(name)})
    data = {quantities[q]: sp.Symbol('d_' + str(i)) for i, q in enumerate(selection['parameters'])}
    keys = list(selection['parameters'].values())
    made = sp.simplify(expression.subs(replace).xreplace(data))
    symbols = [data[quantities[q]] for q in selection['parameters']]
    if made.free_symbols - {volume, *values, *symbols} or made.atoms(sp.core.function.AppliedUndef):
        raise ValueError('The recorded equation depends on more than the flow, the liquid and the data.')
    call = sp.lambdify([*symbols, *values, volume], made, 'math')
    # Two keys can name the same datum (gravity of the vessel and of the path).
    return lambda table, *more: float(call(*[table[k] for k in keys], *more))


@functools.lru_cache(maxsize=32)
def outlet(identity, version, mark):
    """f(data, F, V, v) of the recorded momentum equation of the outlet path: dF/dt with F kg/s leaving, V m3 of liquid and v m3/kg.

    It grows with the liquid volume, so a steady state with a positive level exists exactly when f(data, F, 0, v) < 0.
    `mark` is the fingerprint of the publication."""
    import sympy as sp
    replayed, quantities, selection = _catalogue(identity, version)
    state = next(row for row in selection['states'] if selection['initialValues'].get(row['quantityId']) == OUTFLOW)
    flow, rate = quantities[state['quantityId']], replayed.graph.nodes[state['equationId']].equation.rhs
    level = next(q for q in rate.atoms(sp.core.function.AppliedUndef) if q.func.__name__.startswith('liquid_volume__'))
    slope = sp.diff(rate, level)
    if sp.diff(slope, level) != 0 or slope.is_zero:
        raise ValueError(f'{identity}: the outlet does not depend on the level as expected.')
    return _function(rate, (flow.func.__name__, 'liquid_volume__'), quantities, selection)


@functools.lru_cache(maxsize=32)
def valve(identity, version, mark):
    """f(data, F, F2, V, v): the pressure drop of the control valve with F and F2 kg/s through the first and the second outlet."""
    replayed, quantities, selection = _catalogue(identity, version)
    row = next(r for r in selection['reconstructions'] if str(quantities[r['quantityId']]) == 'valveDrop(t)')
    drop = replayed.graph.nodes[row['equationId']].equation.rhs
    return _function(drop, ('liquidMassFlow', 'secondMassFlow', 'liquid_volume__'), quantities, selection)


class Reactor:
    """The steady state of one published reactor for any liquid that enters it.

    Its rates are those that the Engine solves. The entering liquid adds its component flows and its enthalpy to the balances, so
    another feed changes these terms only; they are replaced on top of the feed with which the unit was prepared."""
    def __init__(self, unit, data):
        from core.compilador.flowsheet_network import prepare
        given = {key: value for key, value in data.items() if key not in FEED.values()}
        self.system = prepare(flowsheet_of(unit, given), 'steady')[0]
        stage = self.system.dynamic.stages[0]
        closure = next(c for c in stage.closures if getattr(c, 'liquid_only', False))
        self.package, self.species, self.anchor = closure.package, tuple(closure.species), closure.anchor
        self.weights = np.array(closure.molar_masses, float)
        names = [str(q) for q in stage.states]
        self.masses = [next(i for i, n in enumerate(names) if n.startswith('m__') and n.endswith(f'__{k}(t)')) for k in (c['id'] for c in unit['components'])]
        self.energy = next(i for i, n in enumerate(names) if n.startswith('H__'))
        self.flow = names.index('liquidMassFlow(t)')
        defaults = {row['id']: row['default'] for row in unit['parameters']}
        feed = next(f for f in unit['feeds'] if f['port'] == 'feed')
        parts = np.array([feed['default'][c['id']] for c in unit['components']])
        moles = parts / self.weights if feed['basis'] != 'molar' else parts
        moles = moles * defaults[FEED['flow']] / float(moles @ self.weights)
        self.base = moles * self.weights, self._caloric(moles, defaults[FEED['temperature']], defaults[FEED['pressure']], self.anchor)
        self.known = {}

    def _caloric(self, moles, T, P, anchor):
        return bridge.phase_caloric(self.package, self.species, T, P, list(moles), anchor=anchor, liquid_only=True)['H']

    def _shift(self, moles, P):
        """H in the reference of the unit minus H in that of the package: linear in the amounts, whatever the temperature."""
        T = 320.
        return self._caloric(moles, T, P, self.anchor) - self._caloric(moles, T, P, None)

    def solve(self, moles, enthalpy, P, last=None):
        """(moles that leave, their enthalpy in the reference of the package, masses inside, state) for the entering liquid.

        `last` is the state of a similar case, where the search starts. The caller keeps it, so that the same plant is always followed by
        the same steps to the same digits."""
        from core.solvers.nonlinear import NonlinearError, solve
        system, moles = self.system, np.asarray(moles, float)
        key = None if last is None else last.tobytes(), moles.tobytes(), enthalpy, P
        if key in self.known:
            return self.known[key]
        change = np.zeros(len(system.scales))
        change[self.masses] = moles * self.weights - self.base[0]
        change[self.energy] = enthalpy + self._shift(moles, P) - self.base[1]
        settings = system.stages[0].config
        root = None
        for seed in (last, system.seed):
            if seed is None:
                continue
            try:
                root = solve(lambda y: system.residual(y) + change, system.jacobian, seed, system.bounds, system.scales, system.residual_scales,
                             admissible=system.admissible, residual_tolerance=settings['residualTolerance'], step_tolerance=settings['stepTolerance'],
                             max_iterations=settings['maxIterations'], max_backtracks=settings['maxBacktracks'], linear_solver=system.linear_policy['selected'],
                             root_jacobian=system.phase_jacobian)[0]
                break
            except (NonlinearError, ValueError, ArithmeticError):
                continue
        if root is None:
            raise ValueError('The reactor has no steady state that could be found.')
        inside = root[self.masses]
        out = inside / inside.sum() * float(moles @ self.weights) / self.weights
        H = root[self.energy] / inside.sum() * float(moles @ self.weights)
        answer = out, float(H - self._shift(out, P)), inside, root
        if len(self.known) > 500:
            self.known.clear()
        self.known[key] = answer
        return answer


@functools.lru_cache(maxsize=8)
def _reactor(identity, version, mark, data):
    return Reactor(library.load(identity, version), dict(data))


def reactor(unit, data):
    """The published reactor with the given data; its preparation takes seconds, so the last ones are kept."""
    return _reactor(unit['id'], unit['templateVersion'], unit['certificate']['fingerprint'],
                    tuple(sorted((key, value) for key, value in data.items() if key not in FEED.values())))
