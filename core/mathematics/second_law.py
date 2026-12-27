"""Second law: local entropy balance, boundary operations and typed inequalities.

The local law enters a model only through the recorded operation
`declare_entropy_balance`; a history without it is unchanged. Integration, Gauss
and Reynolds stay the shared operations of the mass and energy families.

Inequalities. sigma >= 0 is a typed domain premise, never an equation. It is
used in two ways only: the integral of a nonnegative density is nonnegative, and
a nonnegative quantity may be replaced by a recorded expression equal to it.
Neither produces an equality. `equilibrium_condition` produces one, and only from
two further recorded premises: the state is an equilibrium state (no admissible
process produces entropy) and the process rate may take both signs.
"""
import sympy as sp
from sympy.core.function import AppliedUndef

from .errors import MathematicsError
from .operators import BoundaryFlux, Divergence, StateDifferential, VolumeIntegral, is_coordinate

RULES = ('declare_entropy_balance', 'close_boundary', 'factor_uniform', 'substitute_integral', 'partition_boundary',
         'process_rate', 'integrate_inequality', 'apply_inequality', 'equilibrium_condition')
# Rules with a second equation input in `relation`.
RELATION_RULES = ('declare_entropy_balance', 'substitute_integral')
# Rules that read typed domain premises.
DOMAIN_RULES = ('integrate_inequality', 'apply_inequality', 'equilibrium_condition')
REQUIRED = {
    'declare_entropy_balance': ['sources', 'relation', 'symbol', 'reason'],
    'close_boundary': ['sources', 'symbol', 'reason'],
    'factor_uniform': ['sources'],
    'substitute_integral': ['sources', 'relation'],
    'partition_boundary': ['sources', 'symbol', 'surfaces', 'reason'],
    'process_rate': ['sources', 'symbol', 'reason'],
    'integrate_inequality': ['sources', 'domains'],
    'apply_inequality': ['sources', 'domains'],
    'equilibrium_condition': ['sources', 'symbol', 'domains', 'reason']}

ENTROPY = {'M': 1, 'L': 2, 'T': -2, 'Theta': -1}


def read_operation(op):
    """Shape of the additive second-law rules (27 December 2026)."""
    from .contract import keys
    if 'surfaces' in op:
        surfaces = op['surfaces']
        if op['kind'] != 'partition_boundary' or not isinstance(surfaces, list) or not 1 <= len(surfaces) <= 12:
            raise MathematicsError('Name between one and twelve surfaces, only in a boundary partition.')
        for surface in surfaces:
            keys(surface, ['rate', 'temperature'])
            if any(not isinstance(v, str) or not v.strip() or len(v) > 160 for v in surface.values()):
                raise MathematicsError('Each surface needs its outward rate and its uniform temperature.')
        if len({s['rate'] for s in surfaces}) != len(surfaces):
            raise MathematicsError('Each surface has its own outward rate.')
    if op['kind'] in ('integrate_inequality', 'apply_inequality') and len(op.get('domains') or []) != 1:
        raise MathematicsError('Select exactly one recorded nonnegative domain.')


def reject(key, code, message):
    error = MathematicsError(key + ': ' + message)
    error.code = code
    error.location = key
    raise error


# --- expressions ---------------------------------------------------------------------------------------------

def _integrals(expression):
    return sorted(expression.atoms(VolumeIntegral, BoundaryFlux), key=sp.default_sort_key)


def _expand(expression):
    """Distribute products inside each integral; its linearity then splits the sum."""
    return expression.replace(lambda n: isinstance(n, (VolumeIntegral, BoundaryFlux)),
                              lambda n: n.func(sp.expand(n.args[0]), *n.args[1:]))


def _spatial(expression, bound=()):
    return any(is_coordinate(symbol) or symbol in bound for symbol in expression.free_symbols)


def _uniform_function(factor, bound):
    """A number, or a power of a function whose arguments are not spatial.

    A bare symbol inside an integral is a field written without arguments (the
    velocities v and v_b of the component balances), so it is never taken out."""
    if factor.is_number:
        return True
    base = factor.base if factor.is_Pow and factor.exp.is_number else factor
    return isinstance(base, AppliedUndef) and not _spatial(base, bound)


def _apply(graph, key, source, mapping, title, rule, inputs, assumptions, family):
    equation = graph.nodes[source].equation
    left, right = _expand(equation.lhs).xreplace(mapping), _expand(equation.rhs).xreplace(mapping)
    graph.add(key, left, right, title, rule, (source, *inputs), assumptions, family, kind=graph.nodes[source].kind)


# --- the local law ---------------------------------------------------------------------------------------------

def declare_entropy_balance(graph, key, fundamental, first_law, entropy, reason, units, dimension, owner, family):
    """Local entropy balance of the region whose first law and Gibbs relation are given.

    d(rho s)/dt = -div(rho s v) - div(j_s) + sigma, sigma >= 0 and, at local
    equilibrium, j_s = q/T - sum_i g_i j_i/T with g_i the chemical potential per
    unit mass. rho, v and q are read from the first law, and j_i from the
    component balances, so every family keeps one identity per field."""
    names = {}
    for field in graph.nodes[first_law].equation.atoms(AppliedUndef):
        names.setdefault(field.func.__name__, field)
    scope = '__' + owner
    fields = [names.get(name + scope) for name in ('rho_mixture', 'velocity_energy', 'heat_flux_energy')]
    if graph.nodes[first_law].rule != 'declared_law' or any(field is None for field in fields):
        reject(key, 'entropy_first_law', 'Select the local first law of the same region: it supplies the density, velocity and heat flux of the entropy balance.')
    if not isinstance(entropy, AppliedUndef) or len(entropy.args) != 1 or dimension(entropy, units) != ENTROPY \
            or graph.nodes[fundamental].rule != 'declared_law' or not graph.nodes[fundamental].equation.has(StateDifferential(entropy)):
        reject(key, 'entropy_inventory', 'Select the fundamental thermodynamic relation of the region and its entropy S (J/K).')
    density, velocity, heat = fields
    point = density.args
    time = point[-1]
    if entropy.args != (time,):
        reject(key, 'entropy_inventory', 'The entropy inventory must depend on the time coordinate of the first law.')
    used = {f.func.__name__ for node in graph.nodes.values() for f in node.equation.atoms(AppliedUndef)}
    if 's_specific' + scope in used:
        reject(key, 'entropy_balance_repeated', 'This region already has its entropy balance.')

    def field(name, unit, display, args=point):
        value = sp.Function(name + scope)(*args)
        units[value] = unit
        graph.names[value] = display
        return value
    specific = field('s_specific', 'J/(kg*K)', r's(\mathbf x,t)')
    flux = field('entropy_flux', 'W/(m2*K)', r'\mathbf j_s')
    production = field('entropy_production', 'W/(m3*K)', r'\sigma(\mathbf x,t)')
    total = field('entropy_production_rate', 'W/K', r'\dot\Sigma(t)', (time,))
    temperature = field('T', 'K', r'T(\mathbf x,t)')
    diffusion = {}
    for node in graph.nodes.values():
        for f in node.equation.atoms(AppliedUndef):
            if f.func.__name__.startswith('j__' + owner + '__') and f.args == point:
                diffusion[f.func.__name__.split('__')[-1]] = f
    graph.add(key, sp.Derivative(density * specific, time, evaluate=False),
              -Divergence(density * specific * velocity) - Divergence(flux) + production,
              'Local second law · entropy balance with production', 'declared_law', assumptions=(reason,), family=family, kind='balance')
    exchange = heat / temperature
    for component, j in sorted(diffusion.items()):
        potential = field('mass_potential_' + component, 'J/kg', r'g_{' + component + r'}(\mathbf x,t)')
        exchange -= potential * j / temperature
    graph.add(key + '.flux', flux, sp.expand(exchange), 'Entropy flux at local equilibrium', 'constitutive_relation',
              assumptions=('Local equilibrium; g_i is the chemical potential of component i per unit mass; absolute temperature',
                           'Diffusive fluxes of the recorded component balances: ' + (', '.join(sorted(diffusion)) or 'none is recorded for this region')),
              family=family, kind='constitutive')
    graph.add(key + '.inventory', entropy, VolumeIntegral(density * specific), 'Define the entropy inventory of the region', 'definition', family=family)
    graph.add(key + '.production', total, VolumeIntegral(production), 'Define the entropy production of the region', 'definition', family=family)
    graph.declare_domain(key + '.second-law', key, production, 'nonnegative', 'Second law: no process destroys entropy at any point')
    graph.nodes[key + '.second-law'].title = 'Second law · nonnegative local entropy production'
    return tuple(key + suffix for suffix in ('.flux', '.inventory', '.production', '.second-law'))


# --- boundary and integral operations --------------------------------------------------------------------------

def close_boundary(graph, key, source, field, boundary_velocity, reason, dimension, units, family):
    """Boundary premise for one field: a velocity follows the boundary, a flux does not cross it.

    (v - v_b).n = 0 replaces the flux of phi v by the flux of phi v_b;
    j.n = 0 removes the flux of phi j. The interior values are not restricted."""
    if not isinstance(field, (sp.Symbol, AppliedUndef)):
        reject(key, 'boundary_field', 'Select a velocity or a flux field.')
    is_velocity = dimension(field, units) == {'L': 1, 'T': -1}
    equation = graph.nodes[source].equation
    targets = [n for n in _integrals(sp.Tuple(_expand(equation.lhs), _expand(equation.rhs))) if isinstance(n, BoundaryFlux) and n.has(field)]
    if not targets:
        reject(key, 'boundary_field_absent', 'The selected equation has no boundary flux carried by ' + str(field) + '. Apply Gauss first.')
    premise = (reason, ('No material crosses the boundary: (v - v_b).n = 0 at every boundary point' if is_velocity
                        else str(field) + '.n = 0 at every boundary point') + '; the interior field is not restricted')
    mapping, conditions = {}, []
    for index, target in enumerate(targets, 1):
        carried = sp.diff(target.args[0], field)
        if carried.has(field) or sp.expand(target.args[0] - carried * field) != 0:
            reject(key, 'boundary_field_nonlinear', 'A boundary flux must be linear in the field that carries it.')
        mapping[target] = BoundaryFlux(carried * boundary_velocity) if is_velocity else sp.S.Zero
        condition = key + '.condition.' + str(index)
        graph.add(condition, target, mapping[target], 'Boundary premise · ' + ('no relative material flow' if is_velocity else 'no flux across the boundary'),
                  'assumption', (source,), premise, family, kind='constraint')
        conditions.append(condition)
    _apply(graph, key, source, mapping, 'Apply the boundary premise', 'substitution', conditions, (), family)
    return tuple(conditions)


def factor_uniform(graph, key, source, family):
    """Take spatially uniform factors outside volume and boundary integrals."""
    equation = graph.nodes[source].equation
    mapping = {}
    for node in _integrals(sp.Tuple(_expand(equation.lhs), _expand(equation.rhs))):
        bound = tuple(node.args[1]) if len(node.args) == 2 else ()
        factors = sp.Mul.make_args(node.args[0])
        outside = sp.Mul(*(f for f in factors if _uniform_function(f, bound)))
        inside = sp.Mul(*(f for f in factors if not _uniform_function(f, bound)))
        if outside != 1 and inside != 1:
            mapping[node] = outside * node.func(inside, *node.args[1:])
    if not mapping:
        reject(key, 'nothing_uniform', 'No integral has a factor that is recorded as independent of position. Record the uniformity first (remove dependencies).')
    _apply(graph, key, source, mapping, 'Take spatially uniform factors outside the integral', 'integral_linearity', (),
           ('A factor that depends on time only is constant over the region and its boundary at each instant',), family)


def substitute_integral(graph, key, source, relation, family):
    """Use a recorded definition or condition of one integral inside another equation."""
    recorded = graph.nodes[relation].equation
    residual = _expand(recorded.lhs) - _expand(recorded.rhs)
    found = _integrals(residual)
    if len(found) != 1:
        reject(key, 'integral_relation', 'The relation must define exactly one volume or boundary integral.')
    target, unknown = found[0], sp.Dummy('integral')
    linear = residual.xreplace({target: unknown})
    coefficient = sp.diff(linear, unknown)
    if not coefficient.is_number or coefficient == 0:
        reject(key, 'integral_relation', 'The relation must give the integral with a constant numerical coefficient.')
    value = sp.expand(-linear.xreplace({unknown: sp.S.Zero}) / coefficient)
    equation = graph.nodes[source].equation
    if target not in _integrals(sp.Tuple(_expand(equation.lhs), _expand(equation.rhs))):
        reject(key, 'integral_absent', 'The integral of the relation does not occur in the selected equation.')
    _apply(graph, key, source, {target: value}, 'Substitute the recorded integral', 'substitution', (relation,), (), family)


def partition_boundary(graph, key, source, flux, surfaces, reason, dimension, units, family):
    """Split the boundary into surfaces of uniform temperature with one outward rate each.

    int q.n dA = sum_k R_k and int (q/T).n dA = sum_k R_k/T_k, because T is the
    constant T_k over surface k. The surfaces cover the whole boundary."""
    equation = graph.nodes[source].equation
    targets = [n for n in _integrals(sp.Tuple(_expand(equation.lhs), _expand(equation.rhs))) if isinstance(n, BoundaryFlux) and n.has(flux)]
    if not targets:
        reject(key, 'boundary_field_absent', 'The selected equation has no boundary flux carried by ' + str(flux) + '. Apply Gauss first.')
    for rate, temperature in surfaces:
        if _spatial(rate) or _spatial(temperature):
            reject(key, 'surface_quantity', 'A surface has one outward rate and one uniform temperature; neither depends on position.')
        if dimension(temperature, units) != {'Theta': 1}:
            reject(key, 'surface_quantity', str(temperature) + ' is not an absolute temperature.')
    mapping, conditions = {}, []
    for index, target in enumerate(targets, 1):
        weight = sp.cancel(target.args[0] / flux)
        inverse = 1 / weight
        if weight == 1:
            value = sp.Add(*(rate for rate, _ in surfaces))
        elif isinstance(inverse, AppliedUndef) and dimension(inverse, units) == {'Theta': 1}:
            value = sp.Add(*(rate / temperature for rate, temperature in surfaces))
        else:
            reject(key, 'boundary_weight', 'Only the flux itself or the flux divided by the local temperature can be split by surfaces of uniform temperature.')
        definition = key + '.surfaces.' + str(index)
        graph.add(definition, target, value, 'Partition of the boundary into surfaces of uniform temperature', 'definition', (source,),
                  (reason, 'The ' + str(len(surfaces)) + ' surface(s) cover the whole boundary; each rate is positive outward', 'Absolute surface temperatures'),
                  family, kind='definition')
        conditions.append(definition)
        mapping[target] = value
    _apply(graph, key, source, mapping, 'Substitute the boundary partition', 'substitution', conditions, (), family)
    return tuple(conditions)


# --- from state differentials to rates -------------------------------------------------------------------------

def ancestry(graph, source):
    visited = set()

    def visit(key):
        if key not in visited:
            visited.add(key)
            for item in graph.nodes[key].inputs:
                visit(item)
    visit(source)
    return visited


def process_rate(graph, key, source, time, reason, family, operations):
    """A differential relation between states, taken along the actual process of the region."""
    equation = graph.nodes[source].equation
    differentials = sorted(equation.atoms(StateDifferential), key=sp.default_sort_key)
    if not differentials:
        reject(key, 'no_state_differential', 'Select a relation between state differentials, such as dU = T dS - P dV + sum mu_i dn_i.')
    if not isinstance(time, sp.Symbol):
        reject(key, 'process_coordinate', 'Select the independent time coordinate.')
    for item in sorted(ancestry(graph, source)):
        parts = item.split('.')
        if parts[0] == 'operation' and operations[int(parts[1]) - 1]['kind'] == 'state_variation':
            reject(key, 'virtual_variation', item + ' imposes a virtual variation. A virtual variation is not the actual process; start from the differential relation without it.')
    for differential in differentials:
        quantity = differential.args[0]
        if not isinstance(quantity, AppliedUndef) or quantity.args != (time,):
            reject(key, 'process_coordinate', str(quantity) + ' is not a function of the selected time coordinate only.')
    mapping = {d: sp.Derivative(d.args[0], time, evaluate=False) for d in differentials}
    graph.add(key, equation.lhs.xreplace(mapping), equation.rhs.xreplace(mapping), 'Take the state relation along the process', 'process_rate', (source,),
              (reason, 'The region passes through states of uniform temperature, pressure and chemical potentials at which the relation holds; '
                       'chemical equilibrium is not assumed'), family, kind=graph.nodes[source].kind)


# --- inequalities -----------------------------------------------------------------------------------------------

def _nonnegative(graph, key, id_):
    if id_ not in graph.domains:
        reject(key, 'inequality_premise', 'Select a recorded domain premise, not an equation.')
    premise = graph.domains[id_]
    if premise.domain not in ('nonnegative', 'positive'):
        reject(key, 'inequality_premise', 'The selected domain does not state that ' + str(premise.quantity) + ' is nonnegative.')
    return premise.quantity


def integrate_inequality(graph, key, source, domain_id):
    """The volume integral of a nonnegative density is nonnegative."""
    quantity = _nonnegative(graph, key, domain_id)
    equation = graph.nodes[source].equation
    total, integral = equation.lhs, equation.rhs
    if not isinstance(total, AppliedUndef) or integral != VolumeIntegral(quantity):
        reject(key, 'inequality_integral', 'Select the definition of a quantity as the volume integral of ' + str(quantity) + '.')
    graph.declare_domain(key, source, total, 'nonnegative', 'The volume integral of a nonnegative density is nonnegative')
    node = graph.nodes[key]
    node.title, node.rule, node.inputs = 'Integrate the inequality over the region', 'integral_of_nonnegative', (source, domain_id)


def apply_inequality(graph, key, source, domain_id, family):
    """Replace a nonnegative quantity by the recorded expression equal to it: an inequality, never an equation."""
    from .graph import EquationNode
    quantity = _nonnegative(graph, key, domain_id)
    equation = graph.nodes[source].equation
    if equation.lhs != quantity or equation.rhs.has(quantity):
        reject(key, 'inequality_quantity', 'Select an equation that gives ' + str(quantity) + ' explicitly. Isolate it first.')
    result = sp.Ge(equation.rhs, 0, evaluate=False)
    if equation.rhs.is_number:
        reject(key, 'inequality_trivial', 'The expression has no quantity; the inequality states nothing about the process.')
    graph.nodes[key] = EquationNode(result, 'Sign required by the second law', 'inequality_substitution', (source, domain_id),
                                    ('An inequality: it selects the direction of the process and does not determine a state',), family, 'constraint', True)


def _two_sided(graph, quantity):
    """Whether every recorded premise lets the quantity take both signs arbitrarily near zero."""
    premises = [p for p in graph.domains.values() if p.quantity == quantity]
    for premise in premises:
        if premise.domain in ('real', 'nonzero'):
            continue
        if premise.domain == 'interval' and bool(premise.allowed.start < 0) and bool(premise.allowed.end > 0):
            continue
        return False
    return bool(premises)


def equilibrium_condition(graph, key, source, direction, domain_ids, reason, family):
    """Coefficient of a two-sided rate in the entropy production, set to zero at an equilibrium state.

    Let Sigma = sum_k c_k r_k, with c_k functions of the state. An equilibrium
    state admits no process that produces entropy: Sigma <= 0 for every
    admissible set of rates. With the other rates at zero, c r <= 0 for r > 0 and
    for r < 0, so c = 0. Sigma >= 0 alone never gives this result."""
    unknown = [d for d in domain_ids if d not in graph.domains]
    if unknown:
        reject(key, 'inequality_premise', 'Select recorded domain premises: ' + ', '.join(unknown) + ' is not one.')
    equation = graph.nodes[source].equation
    production = equation.lhs
    if not any(graph.domains[d].quantity == production and graph.domains[d].domain == 'nonnegative' for d in domain_ids):
        reject(key, 'production_inequality', 'Select an equation that gives the entropy production explicitly, and its nonnegative domain premise.')
    law = [d for d in domain_ids if graph.domains[d].quantity == production]
    if not any(graph.nodes[item].rule == 'integral_of_nonnegative' for item in law):
        reject(key, 'production_inequality', 'The sign of the production must follow from the local second law (integrate the inequality), not from a separate declaration.')
    rates = list(dict.fromkeys(graph.domains[d].quantity for d in domain_ids if graph.domains[d].quantity != production))
    if direction not in rates:
        reject(key, 'process_direction', 'Record the domain of the process rate ' + str(direction) + ' and select it: the premise that both signs are admissible must be explicit.')
    state = [n.equation for n in graph.nodes.values() if n.rule == 'declared_law' and n.equation.has(StateDifferential)]
    for rate in rates:
        if any(relation.has(rate) for relation in state):
            reject(key, 'process_direction', str(rate) + ' describes the state in the fundamental thermodynamic relation; it is not the rate of a process.')
        if not _two_sided(graph, rate):
            reject(key, 'one_sided_direction', str(rate) + ' may take one sign only. The second law then gives an inequality for its coefficient, not an equality.')
    expression = sp.expand(equation.rhs)
    if expression.has(production) or expression.has(sp.Derivative, StateDifferential, VolumeIntegral, BoundaryFlux):
        reject(key, 'production_not_reduced', 'The production still contains rates or integrals. Substitute the recorded balances first.')
    if sp.simplify(expression.xreplace({rate: sp.S.Zero for rate in rates})) != 0:
        reject(key, 'production_other_process', 'The production does not vanish when the named rates vanish: another process also produces entropy.')
    coefficients = {rate: sp.diff(expression, rate) for rate in rates}
    if any(sp.simplify(c).has(*rates) for c in coefficients.values()):
        reject(key, 'production_not_linear', 'The production must be linear in the process rates, with coefficients that depend on the state only.')
    coefficient = sp.simplify(coefficients[direction])
    if coefficient == 0:
        reject(key, 'process_direction', 'The rate ' + str(direction) + ' does not produce entropy; it gives no condition.')
    if coefficient.is_number:
        reject(key, 'production_not_linear', 'The coefficient of the rate is a nonzero number: no state is an equilibrium state for it.')
    graph.add(key, coefficient, 0, 'Equilibrium condition from the second law', 'two_sided_inequality', (source, *domain_ids),
              (reason, 'Equilibrium state: no admissible process produces entropy, so ' + str(production) + ' <= 0 for every admissible ' + ', '.join(map(str, rates)),
               str(direction) + ' may take both signs, with the other rates at zero; a coefficient c with c r <= 0 for both signs is zero'),
              family, kind='constraint')


# --- dispatch ----------------------------------------------------------------------------------------------------

def replay(graph, key, op, quantities, units, locations, dimension, operations):
    """Apply one second-law operation. Returns the ids of the auxiliary nodes; the caller records the receipt."""
    kind, family, source = op['kind'], op['family'], op['sources'][0]
    owner = locations.get(source, 'system')

    def quantity(identity):
        if identity not in quantities:
            reject(key, 'unknown_quantity', 'The selected quantity changed. Select it again from the current equation graph.')
        return quantities[identity]
    created = ()
    if kind == 'declare_entropy_balance':
        if locations.get(op['relation']) != owner:
            reject(key, 'entropy_first_law', 'The first law and the thermodynamic relation belong to different regions.')
        created = declare_entropy_balance(graph, key, source, op['relation'], quantity(op['symbol']), op['reason'], units, dimension, owner, family)
    elif kind == 'close_boundary':
        velocity = sp.Symbol('v_b__' + owner, real=True)
        units.setdefault(velocity, 'm/s')
        created = close_boundary(graph, key, source, quantity(op['symbol']), velocity, op['reason'], dimension, units, family)
    elif kind == 'factor_uniform':
        factor_uniform(graph, key, source, family)
    elif kind == 'substitute_integral':
        substitute_integral(graph, key, source, op['relation'], family)
    elif kind == 'partition_boundary':
        surfaces = [(quantity(s['rate']), quantity(s['temperature'])) for s in op['surfaces']]
        created = partition_boundary(graph, key, source, quantity(op['symbol']), surfaces, op['reason'], dimension, units, family)
    elif kind == 'process_rate':
        process_rate(graph, key, source, quantity(op['symbol']), op['reason'], family, operations)
    elif kind == 'integrate_inequality':
        integrate_inequality(graph, key, source, op['domains'][0])
    elif kind == 'apply_inequality':
        apply_inequality(graph, key, source, op['domains'][0], family)
    else:
        equilibrium_condition(graph, key, source, quantity(op['symbol']), op['domains'], op['reason'], family)
    for item in created:
        locations[item] = owner
    return created

