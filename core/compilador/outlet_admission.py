"""Admission of a gas outlet whose flow is deduced from the momentum balance.

The deduced mass flux G is true for any interior state and any stream that carries it. Four recorded relations tie it
to the volume, and each is compared here with the package quantities before anything is integrated:

    p_r = P of the volume                  rho_r = M/v of its vapour phase
    sum_i q_i = (positive data) * G        q_i and h of that stream: vapour composition and enthalpy

The comparison is the numerical identity test of `stream_relations`: the same expressions at several package states. The
data keep one value while the state changes, first generic values and then the bound ones, so a factor that depends on
the state, on a time input or on a second flow is found. A correct law in another algebraic form has the same values.

A threshold outside the sampled states is not found by numbers. The factor sum_i q_i / G is therefore also reduced
symbolically: after cancellation it may contain data only.
"""
import sympy as sp

from . import stream_relations as streams
from .derived_graph import LoweringError

CODE = 'unsupported_momentum_regime'
PRESSURES = (3e4, 1.1e5, 4e5)      # Pa; states of ordinary size, for a law that changes at a pressure threshold


def _refuse(message, key):
    raise LoweringError(CODE, message, key)


def _without(system, quantity):
    return {q: value for q, value in system.replacements.items() if q != quantity}


def _occurs(system, quantity):
    """Whether a selected row still depends on `quantity` after the other recorded relations are applied."""
    others = _without(system, quantity)
    rows = [*system.selection['states'], *system.selection.get('algebraic', [])]
    return any(system._expand(side, others).has(quantity) for row in rows
               for side in system.graph.nodes[row['equationId']].equation.args)


def _probes(system, closures, closure):
    """Two lists of states; the data have one value in each list: generic, then bound."""
    generic = streams.Probe(system, closures)
    symbols = [generic.symbols.get(q) or q for q in generic.symbols]
    pressure = generic.symbols.get(closure.P) or closure.P
    lists = []
    for data in ({s: generic.generic(s) for s in symbols}, streams.bound_data(system)):
        options = [{'offset': 40 * k} for k in range(3)] + [{'offset': 40 * k, 'wide': True} for k in range(6)]
        states = [streams.Probe(system, closures, bound=data, **o) for o in options]
        if pressure not in data:
            states += [streams.Probe(system, closures, offset=40 * k, bound={**data, pressure: p}) for k, p in enumerate(PRESSURES)]
        lists.append(states)
    return lists


def check(system, owner, used):
    """`used`: ids of the equations behind the selected state and algebraic rows."""
    key = 'momentum.' + owner + '.expansion.mass-flux'
    flux = system.graph.nodes[key].equation
    selected = any(row['equationId'] == key for row in system.selection['reconstructions'])
    if key not in used and not (selected and _occurs(system, flux.lhs)):
        _refuse('Use the outlet flow deduced from the momentum balance of ' + owner + ' in its balances; the flow of a pressure-driven '
                'outlet is not prescribed.', key)
    closures = list(getattr(system.closures, 'closures', system.closures) or [])
    closure = next((c for c in closures if c.owner == owner), None)
    if closure is None or 'V' not in closure.phases:
        _refuse('The gas outlet of ' + owner + ' needs a property package with a vapour phase in that volume; its interior pressure and '
                'density are compared with the package state.', key)
    lists = _probes(system, closures, closure)
    states = [probe for group in lists for probe in group]
    output = {k: q for q, k in closure.output_map}
    interior = {name: sp.Function(name + '__' + owner)(system.time) for name in ('p_r', 'rho_r', 'p_exterior')}
    laws = {}
    for name, quantity in interior.items():
        found = states[0].laws(quantity)
        if not found:
            _refuse('Record the relation that gives ' + str(quantity) + ' for the gas outlet of ' + owner + '.', key)
        laws[name] = found[0]
        for probe in states:
            streams.one_law(probe, quantity, None)
    for name, meaning, expected in (('p_r', 'the pressure of the volume', lambda p: p(closure.P)),
                                    ('rho_r', 'the density of its vapour phase, phase_M/phase_v', lambda p: p(output['M', 'V']) / p(output['v', 'V']))):
        for probe in states:
            if not streams.close(probe(laws[name][1]), expected(probe)):
                _refuse('The interior quantity ' + str(interior[name]) + ' of the gas outlet of ' + owner + ' is not ' + meaning + '.', laws[name][0] or key)
    own = {*closure.amounts, *output.values(), closure.U, closure.H, closure.V,
           *(q for q in system.states if ('__' + q.func.__name__ + '__').find('__' + owner + '__') >= 0)} - set(system.parameter_symbols)
    if system._expand(laws['p_exterior'][1], states[0].replacements).atoms(sp.Symbol, streams.AppliedUndef) & own:
        _refuse('The exterior pressure of the gas outlet of ' + owner + ' depends on the state of the same volume.', laws['p_exterior'][0] or key)
    for probe in states:      # a law that was substituted in the rows has no reconstruction of its own
        for name, quantity in interior.items():
            probe.replacements.setdefault(quantity, laws[name][1])
    carrying = [s for s in system.model['corrientes'] if s['desde'] == owner and _carries(system, owner, s, flux, lists)]
    if not carrying:
        _refuse('No stream that leaves ' + owner + ' has a total flow equal to a positive constant (area and discharge coefficient) times '
                'the deduced mass flux. A declared flow or a factor that depends on the state is not admitted.', key)
    for stream in carrying:
        _vapour(system, owner, closure, stream, states)
        left = _left_in_factor(system, closure, stream, flux, states[0])
        if left:
            _refuse('The flow of stream ' + str(stream['id']) + ' is not a constant times the deduced mass flux of ' + owner + ': its factor '
                    'depends on ' + ', '.join(left) + '.', key)


def _flows(system, stream, probe):
    quantities = [sp.Function(f"q__{stream['id']}__{c}")(system.time) for c in stream['componenteIds']]
    return [streams.one_law(probe, q, stream['id']) for q in quantities]


def _carries(system, owner, stream, flux, lists):
    """Whether the total flow is constant positive data times the flux; a stream that mixes the flux with another flow is refused."""
    for group in lists:
        ratios = [sum(value for _, value in _flows(system, stream, probe)) / probe(flux.rhs) for probe in group]
        if not all(streams.close(ratio, ratios[0]) for ratio in ratios):
            quantities = [sp.Function(f"q__{stream['id']}__{c}")(system.time) for c in stream['componenteIds']]
            others = _without(system, flux.lhs)
            if any(system._expand(law, others).has(flux.lhs) for q in quantities for _, law in lists[0][0].laws(q)):
                _refuse('The flow of stream ' + str(stream['id']) + ' is not a constant times the deduced mass flux of ' + owner + ': it has another '
                        'flow or a factor that depends on the state.', 'momentum.' + owner + '.expansion.mass-flux')
            return False
    # The last group has the bound data.
    if not sp.re(ratios[0]) > 0:
        _refuse('With the bound data, stream ' + str(stream['id']) + ' has a flow opposite to the deduced mass flux of ' + owner + ', or none. '
                'The discharge coefficient and the area must be positive.', 'momentum.' + owner + '.expansion.mass-flux')
    return True


def _left_in_factor(system, closure, stream, flux, probe):
    """Names of the states, package quantities or time that stay in (total flow)/G after cancellation."""
    output, G = {k: q for q, k in closure.output_map}, sp.Dummy('G', positive=True)      # the outlet is valid for G > 0 only
    masses = list(closure.constants)
    fractions = [output['x', 'V', i] for i in range(len(masses))]
    if closure.single:      # one phase: x_i = n_i / sum(n)
        amounts = [system._expand(q, probe.replacements) for q in closure.amounts]
        values = [n / sum(amounts) for n in amounts]
    else:
        values = [*fractions[:-1], 1 - sum(fractions[:-1])]
    package = {**dict(zip(fractions, values)), output['M', 'V']: sum(x * m for x, m in zip(values, masses))}
    others = {q: value for q, value in probe.replacements.items() if q != flux.lhs}
    laws = [probe.laws(sp.Function(f"q__{stream['id']}__{c}")(system.time))[0][1] for c in stream['componenteIds']]
    flows = [system._expand(law, others) for law in laws]
    if any(flow.has(flux.lhs) for flow in flows):
        factor = sp.cancel(sp.together(sum((flow.xreplace({flux.lhs: G}) / G).xreplace(package) for flow in flows)))
    else:      # the flux itself was substituted in the balances
        factor = _squared_factor(system, closure.owner, flows, system._expand(flux.rhs, others), package, others)
    allowed = {*system.parameter_symbols, *system.parameter_symbols.values(), *masses}
    left = {a for a in factor.atoms(streams.AppliedUndef, sp.Derivative, sp.Dummy) if a not in allowed}
    if not left and system.time in factor.xreplace({a: sp.Dummy() for a in allowed}).free_symbols:
        left = {system.time}
    return sorted(str(a) for a in left)


def _squared_factor(system, owner, flows, flux, package, others):
    """((sum of the flows)/flux)^2 when the flows contain the expanded flux: a root and powers of the pressure ratio r.

    The square removes the root. With kappa = 1 + k and r = s^kappa every power of r is a product of s and s^k, so equal
    forms cancel exactly."""
    first = next(flow for flow in flows if flow != 0)
    share = sp.cancel(sp.together(sum((flow / first).xreplace(package) for flow in flows)))
    squared = (first / flux) ** 2
    s, k = sp.Dummy('pressure ratio', positive=True), sp.Dummy('kappa - 1', positive=True)
    inner, outer = (system._expand(sp.Function(name + '__' + owner)(system.time), others) for name in ('p_r', 'p_exterior'))
    linear = next((a for a in sorted(outer.atoms(sp.Symbol, streams.AppliedUndef) - {system.time}, key=sp.srepr)
                   if not inner.has(a) and outer.diff(a) != 0 and not outer.diff(a).has(a)), None)
    if linear is not None:
        slope = outer.diff(linear)
        exterior = (inner * s ** (1 + k) - outer.xreplace({linear: sp.S.Zero})) / slope
        squared = squared.xreplace({linear: exterior}).xreplace({sp.Symbol('kappa__' + owner, real=True): 1 + k})
        squared = squared.replace(lambda e: isinstance(e, sp.log), lambda e: sp.expand_log(sp.log(sp.cancel(e.args[0]))))

        def power(e):      # exp(c log(s) + d) = s^c exp(d)
            exponent = sp.expand(e.args[0])
            c = exponent.coeff(sp.log(s))
            return s ** sp.cancel(c) * sp.exp(exponent - sp.expand(c * sp.log(s)))
        squared = sp.expand_power_exp(squared.replace(lambda e: isinstance(e, sp.exp), power))
    return sp.cancel(sp.together((squared * share ** 2).xreplace(package)))


def _vapour(system, owner, closure, stream, states):
    name, output = stream['id'], {k: q for q, k in closure.output_map}
    position = {str(c): i for i, c in enumerate(closure.components)}
    volume = next(v for v in system.model['volumenes'] if v['id'] == owner)
    if {str(c) for c in stream['componenteIds']} != set(position):
        _refuse('Stream ' + str(name) + ' carries the gas of ' + owner + ' and needs all of its components.', None)
    order = [position[str(c)] for c in stream['componenteIds']]
    averages = [sp.Function(f'energy_average_{k}__{name}')(system.time) for k in streams.transported(system, owner)] if volume['balances']['energia'] else []
    for probe in states:
        weights = [probe(output['x', 'V', i]) * sp.Float(closure.molar_masses[i], streams.DIGITS) for i in order]
        streams.check_composition(name, _flows(system, stream, probe), weights, 'the mole fraction and molar mass of the vapour phase of ' + owner)
        if averages:
            laws = [streams.one_law(probe, q, name) for q in averages]
            if not streams.close(sum(value for _, value in laws), probe(output['h', 'V']) / probe(output['M', 'V'])):
                streams.refuse('stream_enthalpy_mismatch', 'The specific enthalpy recorded for stream ' + str(name) + ' is not that of the vapour '
                               'phase of ' + owner + ', phase_h/phase_M.', name, laws[0][0])
