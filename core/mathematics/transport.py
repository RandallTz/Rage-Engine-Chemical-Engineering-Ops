"""Advection, flux laws with a direction, and conditions on a named flux (D1, 31 December 2026).

Every rule acts on a local balance ``d(phi)/dt = -div(F) + ...`` that the graph already holds. None of them adds a
balance: they record one premise, or carry out one identity.

- ``sum_components``: the component balances of a region, added over all components, give the balance of the total mass.
  Its three premises are recorded one by one (sum of densities, mass-average velocity, mass conserved by reactions).
- ``declare_velocity``: the velocity of a law is given data. Its physical components are typed on the axes of one chart.
- ``reduce_advection``: div(w f v) becomes w v.grad(f) - f d(w)/dt, only through a recorded mass balance
  d(w)/dt + div(w v) = 0 selected by the user. Without that row the conservative form stays.
- ``declare_flux_law``: flux = -K grad(u), with K a scalar or a symmetric tensor in the axes of the chart, that may
  depend on position and on the fields.
- ``apply_heat_capacity``: dh = c dT in a balance that is already in its v.grad(h) form.
- ``declare_flux_condition``: the outward normal component of the total flux F, or of its diffusive part, on one side.

The velocity is not deduced here (slice D2). Nothing is discretized or solved.
"""
import sympy as sp
from sympy.core.function import AppliedUndef

from core.unidades import interpretar, unidad_SI

from . import boundary, expansion
from .domains import CHARTS, axis_name, chart_axes
from .errors import MathematicsError
from .graph import math_latex
from .operators import (Advection, BoundaryTrace, CHART_TYPES, ChartTensor, ChartVector, ComponentSum, Contraction, Divergence, Gradient,
                        NormalComponent, StateDifferential, VolumeIntegral, BoundaryFlux, field_coordinates, is_coordinate)

RULES = ('sum_components', 'declare_velocity', 'reduce_advection', 'declare_flux_law', 'apply_heat_capacity', 'declare_flux_condition')
RELATION_RULES = ('reduce_advection',)
DOMAIN_RULES = ('declare_flux_condition',)
# Rules whose result is a premise or a new condition, not a consequence of the rows they read.
PREMISES = ('declare_velocity', 'declare_flux_law', 'declare_flux_condition')
FIELDS = ('components', 'closes')
REQUIRED = {
    'sum_components': ['sources', 'symbol', 'reason'],
    'declare_velocity': ['sources', 'symbol', 'chart', 'components', 'reason'],
    'reduce_advection': ['sources', 'relation'],
    'declare_flux_law': ['sources', 'symbol', 'potential', 'components', 'reason'],
    'apply_heat_capacity': ['sources', 'symbol', 'potential', 'coefficient', 'reason'],
    'declare_flux_condition': ['sources', 'domains', 'boundary', 'closes', 'reason']}
# What a condition closes, and whether it needs a prescribed value and the field that the stream carries.
CLOSES = {'inlet': (True, True), 'outlet': (False, False), 'closed': (False, False), 'total': (True, False), 'diffusive': (True, False)}

FLUX_LAW_SOURCE = {
    'kind': 'empirical constitutive law',
    'citation': 'J. B. J. Fourier, 1822 (heat); A. Fick, Annalen der Physik 170, 59-86, 1855 (diffusion); L. Onsager, Physical Review 37, 405-426, 1931 (symmetry of the tensor)',
    'validRange': 'Flux linear in the gradient of one potential, at local equilibrium; no flux caused by the gradient of another field'}


def read_operation(op):
    """Shape of the additive transport rules."""
    kind = op['kind']
    if 'components' in op:
        rows, sizes = op['components'], (3,) if kind == 'declare_velocity' else (1, 3, 6)
        if kind not in ('declare_velocity', 'declare_flux_law') or not isinstance(rows, list) or len(rows) not in sizes \
                or any(not isinstance(c, str) or not c.strip() or len(c) > 500 for c in rows):
            raise MathematicsError('Give the three components of a velocity, or one, three or six coefficients of a flux law.')
    if kind == 'declare_flux_law' and (len(op.get('components') or []) > 1) != ('chart' in op):
        raise MathematicsError('A flux law with a direction names the chart of its coefficients; an isotropic one does not.')
    if 'chart' in op and (not isinstance(op['chart'], str) or op['chart'] not in CHARTS):
        raise MathematicsError('Select a supported orthogonal chart.')
    if kind == 'declare_flux_condition':
        if not isinstance(op.get('closes'), str) or op['closes'] not in CLOSES:
            raise MathematicsError('Say which flux the condition closes: inlet, outlet, closed, total or diffusive.')
        value, field = CLOSES[op['closes']]
        if value != ('right' in op) or field != ('symbol' in op):
            raise MathematicsError('An inlet names the transported field and its value in the entering stream; a given flux names its value; an outlet or a closed side has neither.')
        if not isinstance(op.get('domains'), list) or len(op['domains']) != 1:
            raise MathematicsError('Select exactly one declared spatial domain.')
    elif 'closes' in op:
        raise MathematicsError('Only a condition on a flux says which flux it closes.')


# --- shared reading of a local balance ----------------------------------------------------------------------------

def _equation(graph, key):
    equation = graph.nodes[key].equation
    if not isinstance(equation, sp.Equality):
        raise MathematicsError('Select an equation, not a domain condition.')
    if equation.has(VolumeIntegral, BoundaryFlux):
        raise MathematicsError('Select the local form of the balance, before it is integrated over the region.')
    return equation


def _flux(equation):
    """The flux F of d(phi)/dt = -div(F) + ..., with the sign of the law."""
    total = sp.S.Zero
    residual = sp.expand(equation.lhs - equation.rhs, deep=False)
    for term in sp.Add.make_args(residual):
        if not term.has(Divergence):
            continue
        coefficient, rest = term.as_coeff_Mul()
        if coefficient != 1 or not isinstance(rest, Divergence):
            raise MathematicsError('The term ' + str(term) + ' is a scaled divergence, so the flux of the balance is not known. '
                                   'Select the balance before it is multiplied, divided or rearranged.')
        total += rest.args[0]
    if total == 0:
        raise MathematicsError('The selected balance has no divergence of a flux. Select its conservative form, before it is written in coordinates.')
    return total


def _dimension_text(value):
    return unidad_SI(value) if value else '1'


def _axes(chart, fields):
    """Axes of a chart in the owner scope of the fields of a law (y__v1 for the momentum family)."""
    scopes = {str(c)[len(axis_name(c)):] for f in fields for c in field_coordinates(f)}
    if len(scopes) > 1:
        raise MathematicsError('The fields of this law use coordinates of several owners.')
    return chart_axes(chart, next(iter(scopes), ''))


def _with_axes(quantities, units, axes, resolver):
    """The chart axes are names of the entry, also when no field uses them yet."""
    found = dict(quantities)
    for axis in axes:
        found.setdefault(axis_name(axis), axis)
        if found[axis_name(axis)] != axis:
            raise MathematicsError('The name ' + axis_name(axis) + ' is already used by another quantity; it is a coordinate of this chart.')
        if resolver(axis, units) is None:
            units[axis] = '1' if axis_name(axis) in ('phi', 'theta') else 'm'
    return found


def _given_data(expression, axes, what, forbidden=()):
    """Data depend on position and time only; a dependence on an unknown would hide a coupling."""
    for function in expression.atoms(AppliedUndef):
        outside = [str(a) for a in function.args if not isinstance(a, sp.Symbol)]
        if outside or function in forbidden:
            raise MathematicsError(what + ' depends on ' + str(function) + ', which is not given data of position and time.')
    if expression.has(sp.Derivative, Divergence, Gradient, *CHART_TYPES):
        raise MathematicsError(what + ' is an expression without derivatives or operators.')
    _on_axes(expression, axes, what)


def _on_axes(expression, axes, what):
    stray = sorted(str(s) for s in expression.free_symbols if is_coordinate(s) and s not in axes)
    if stray:
        raise MathematicsError(what + ' depends on ' + ', '.join(stray) + ', which is not a coordinate of the selected chart (' + ', '.join(map(str, axes)) + ').')


# --- balance of the total mass ---------------------------------------------------------------------------------------

def _component_law(graph, key):
    """(rho_i, v, j_i, g_i - c_i, time) of an untouched local component balance."""
    node = graph.nodes[key]
    if node.rule != 'declared_law' or node.family != 'matter' or node.inputs:
        return None
    equation = node.equation
    if not isinstance(equation, sp.Equality) or not isinstance(equation.lhs, sp.Derivative) or len(equation.lhs.variables) != 1:
        return None
    density, time = equation.lhs.expr, equation.lhs.variables[0]
    divergences = equation.rhs.atoms(Divergence)
    if not isinstance(density, AppliedUndef) or len(divergences) != 1:
        return None
    divergence = next(iter(divergences))
    source, terms = sp.expand(equation.rhs + divergence), sp.Add.make_args(divergence.args[0])
    carried = [t for t in terms if t.has(density)]
    diffused = [t for t in terms if not t.has(density)]
    if source.has(Divergence) or len(carried) != 1 or len(diffused) != 1 or not isinstance(diffused[0], AppliedUndef):
        return None
    velocity = carried[0] / density
    return (density, velocity, diffused[0], source, time) if isinstance(velocity, (sp.Symbol, AppliedUndef)) else None


def sum_components(graph, key, sources, total, units, dimension, family, reason):
    """d(rho)/dt = -div(rho v), from every component balance of one region."""
    laws = [(source, _component_law(graph, source)) for source in sources]
    for source, law in laws:
        if law is None:
            raise MathematicsError(source + ' is not the local balance of a component as it was declared. Select the fundamental laws of the components, before any substitution.')
    velocity, time = laws[0][1][1], laws[0][1][4]
    if any(law[1] != velocity for _, law in laws):
        raise MathematicsError('The selected components belong to regions with different velocities.')
    region = {k: law for k in graph.nodes if (law := _component_law(graph, k)) is not None and law[1] == velocity}
    missing = sorted(set(region) - set(sources))
    if missing:
        raise MathematicsError('The total needs every component of the region; ' + ', '.join(missing) + ' is not selected.')
    densities = [law[0] for _, law in laws]
    if not isinstance(total, AppliedUndef) or total in densities or set(total.args) != set(densities[0].args):
        raise MathematicsError('Select the density of the mixture, a field of the same coordinates as the densities of the components.')
    if dimension(total, units) != dimension(densities[0], units):
        raise MathematicsError('The density of the mixture and those of the components have different units.')
    generic = len(laws) == 1 and densities[0].func.__name__.endswith('__None')
    add = ComponentSum if generic else (lambda e: e)
    rho, flux, source = (sp.Add(*(add(law[i]) for _, law in laws)) for i in (0, 2, 3))
    graph.add(key + '.sum', sp.Add(*(add(sp.Derivative(law[0], time)) for _, law in laws)), -Divergence(rho * velocity + flux) + source,
              'Add the balances of all the components', 'linear_combination', tuple(sources), ('The sum covers every component of the region',), family, dependent=True)
    graph.add(key + '.density', rho, total, 'The densities of the components add up to the density of the mixture', 'definition', (), (), family, kind='definition')
    graph.add(key + '.velocity', flux, 0, 'The velocity is the mass-average velocity', 'mass_average_identity', (),
              ('The diffusive fluxes are measured from the mass-average velocity, so they add up to zero',
               'A flux law given to every component must keep this sum at zero: with Fick\'s law and uniform density, equal diffusivities; otherwise one component takes the flux that closes the sum'), family, kind='definition')
    created = [key + '.sum', key + '.density', key + '.velocity']
    if source != 0:
        graph.add(key + '.reactions', source, 0, 'Reactions conserve mass', 'mass_conservation_of_reactions', (),
                  ('What the reactions produce and consume adds up to zero mass',), family, kind='definition')
        created.append(key + '.reactions')
    graph.add(key, sp.Derivative(total, time), -Divergence(total * velocity), 'Balance of the total mass', 'component_sum', tuple(created), (reason,), family,
              kind='balance', dependent=True)
    return created


# --- given velocity --------------------------------------------------------------------------------------------------

def declare_velocity(graph, key, source, velocity, op, quantities, units, parse, dimension, resolver, family):
    equation = _equation(graph, source)
    if not isinstance(velocity, (sp.Symbol, AppliedUndef)) or not _transports(equation, velocity):
        raise MathematicsError('Select the velocity that transports the quantity of this balance: it multiplies a scalar under the divergence.')
    speed = {'L': 1, 'T': -1}
    if dimension(velocity, units) != speed:
        raise MathematicsError('The selected quantity is not a velocity.')
    fields = {f for f in equation.atoms(AppliedUndef) if field_coordinates(f)}
    axes = _axes(op['chart'], fields)
    names, reasons, components = _with_axes(quantities, units, axes, resolver), [op['reason']], []
    for axis, text in zip(axes, op['components']):
        component = parse(text, names, reasons, units)
        what = 'The velocity along ' + axis_name(axis)
        _given_data(component, axes, what, fields)
        found = dimension(component, units)
        if component != 0 and found != speed:
            raise MathematicsError(what + ' has the unit ' + _dimension_text(found) + '; a velocity needs m/s.')
        components.append(component)
    vector = ChartVector(*components, sp.Tuple(*axes))
    recorded = {k: n.equation for k, n in graph.nodes.items() if n.rule == 'prescribed_velocity'}
    known = {f for e in recorded.values() for f in e.rhs.atoms(AppliedUndef)}
    fields_of_data = {f for c in components for f in c.atoms(AppliedUndef)}
    unknown = sorted(str(f) for f in fields_of_data - known if any(isinstance(n.equation, sp.Equality) and n.equation.has(f) for n in graph.nodes.values()))
    if unknown:
        raise MathematicsError('The velocity depends on ' + ', '.join(unknown) + ', which another equation of the model determines, so it is not given data.')
    for other, equation in recorded.items():
        if _region(equation.lhs) != _region(velocity) or equation.rhs == vector:
            continue
        given = equation.rhs
        if vector != 0 and given != 0 and given.axes != vector.axes:
            raise MathematicsError(other + ' already gives the velocity of this region on the axes ' + ', '.join(map(str, given.axes)) + '. Matter and energy use the same axes; edit that record to change them.')
        if vector == 0 or given == 0 or any(sp.simplify(p - q) != 0 for p, q in zip(given.components, vector.components)):
            raise MathematicsError(other + ' already gives another velocity to this region. Matter and energy move with the same velocity; edit that record instead.')
        vector = given          # the same field written in another way
    if fields_of_data:
        reasons.append('Given data of position and time: ' + ', '.join(sorted(map(str, fields_of_data))))
    graph.add(key, velocity, vector, 'Given velocity', 'prescribed_velocity', (source,),
              (*reasons, 'The velocity is given data: it is not deduced from the momentum balance',
               'It is the mass-average velocity of the balances that contain it; its components are along the unit vectors of the '
               + expansion.LABELS[op['chart']] + ' chart'), family, kind='constraint')
    return key


def _region(velocity):
    """Owner of a velocity: v__tank and velocity_energy__tank(x, y, z, t) are the same motion."""
    return (velocity.func.__name__ if isinstance(velocity, AppliedUndef) else str(velocity)).partition('__')[2]


def _transports(equation, velocity):
    return any(velocity in sp.Mul.make_args(term) for d in equation.atoms(Divergence) for term in sp.Add.make_args(sp.expand(d.args[0], deep=False)))


# --- from div(w f v) to w v.grad(f) -----------------------------------------------------------------------------------

def _has_position(expression):
    return any(is_coordinate(s) for s in expression.free_symbols)


def _carried(flux):
    """{vector: scalar} of the advective terms of a flux, and the rest."""
    carried, rest = {}, sp.S.Zero
    for term in sp.Add.make_args(sp.expand(flux, deep=False)):
        factors = sp.Mul.make_args(term)
        vectors = [f for f in factors if isinstance(f, ChartVector)]
        if len(vectors) == 1:
            scalar = sp.Mul(*(f for f in factors if f is not vectors[0]))
            carried[vectors[0]] = carried.get(vectors[0], sp.S.Zero) + scalar
        else:
            rest += term
    return carried, rest


def _mass_balance(graph, relation):
    """(w, v, d(w)/dt) of a recorded balance d(w)/dt + div(w v) = 0; any other form is refused."""
    node, equation = graph.nodes[relation], _equation(graph, relation)
    if node.kind != 'balance' or node.family != 'matter':
        raise MathematicsError(relation + ' is not a mass balance. Add the component balances first (total mass), and select that row.')
    flux = _flux(equation)
    carried, rest = _carried(flux)
    if rest != 0 or len(carried) != 1:
        raise MathematicsError('The balance ' + relation + ' has a flux other than one transported density, or its velocity has no recorded components. '
                               'Substitute the given velocity in it; a component with diffusion does not replace the total mass.')
    vector, density = next(iter(carried.items()))
    storage = sp.expand((equation.lhs - equation.rhs).xreplace({d: sp.S.Zero for d in equation.atoms(Divergence)}).doit())
    times = {v for d in storage.atoms(sp.Derivative) for v in d.variables}
    if storage != 0 and (len(times) != 1 or sp.expand(storage - sp.diff(density, next(iter(times)))) != 0):
        raise MathematicsError('The balance ' + relation + ' has a source or a storage that is not that of the transported density, so it does not give div(rho v).')
    return density, vector, storage


def _check_velocity(vector, density, storage):
    """div(w v) + dw/dt of given components: zero, unknown (returned as a statement), or refused."""
    chart = next(name for name, names in CHARTS.items() if names == tuple(axis_name(a) for a in vector.axes))
    from .domains import scale_factors
    if any(is_coordinate(s) and s not in vector.axes for s in density.free_symbols):
        return None, chart
    h = scale_factors(chart, vector.axes)
    H = sp.Mul(*h)
    value = sum((sp.diff(H / s * density * c, a) for a, s, c in zip(vector.axes, h, vector.components)), sp.S.Zero) / H + storage
    return sp.simplify(value), chart


def reduce_advection(graph, key, source, relation, family):
    """Take the velocity out of the divergence with one recorded mass balance."""
    equation = _equation(graph, source)
    density, vector, storage = _mass_balance(graph, relation)
    targets = {d: _carried(d.args[0]) for d in equation.atoms(Divergence)}
    targets = {d: rows for d, rows in targets.items() if vector in rows[0]}
    if not targets:
        raise MathematicsError('The balance does not transport anything with the velocity of ' + relation + '. Substitute the same given velocity in both, '
                               'and select the balance before it is written in coordinates.')
    if any(len(rows[0]) != 1 for rows in targets.values()):
        raise MathematicsError('The balance has more than one velocity; reduce one velocity at a time.')
    residual_value, chart = _check_velocity(vector, density, storage)
    if _violated(residual_value, vector):
        raise MathematicsError('The given velocity does not satisfy the recorded mass balance: d(rho)/dt + div(rho v) = ' + str(residual_value)
                               + '. Correct its components, or keep the conservative form.')
    uniform = not _has_position(density)
    weight = sp.S.One if uniform else density
    value = -storage / density if uniform else -storage           # div(weight v)
    created = [key + '.mass']
    assumptions = []
    if residual_value is not None and residual_value != 0:
        assumptions.append('The given velocity must satisfy the mass balance at every point:')
        assumptions.append(math_latex(sp.Eq(residual_value, 0, evaluate=False), graph.names))
    elif residual_value is None:
        assumptions.append('The given velocity must satisfy this mass balance at every point; it is not verified here because the density is not written in the coordinates of the velocity')
    # The typed premise follows every later substitution of the density or of the velocity (see ``recheck``).
    guards = (sp.Eq(Divergence(density * vector) + storage, 0, evaluate=False),)
    if density.is_nonzero is not True:
        guards = (sp.Ne(density, 0, evaluate=False), *guards)
    graph.add(key + '.mass', Divergence(weight * vector), value, 'Read the divergence of the velocity from the mass balance' if uniform else 'Read the divergence of the mass flux from the mass balance',
              'isolate', (relation,), tuple(assumptions), 'matter', kind='balance', predicates=guards, dependent=True)
    replacements, fraction_total = {}, sp.S.Zero
    for index, target in enumerate(sorted(targets, key=sp.default_sort_key)):
        carried, rest = targets[target]
        fraction = sp.expand(sp.cancel(carried[vector] / weight)) if not uniform else sp.expand(carried[vector])
        fraction_total += fraction * _sign(equation, target)
        identity = key + '.identity.' + str(index + 1)
        graph.add(identity, target, fraction * Divergence(weight * vector) + weight * Advection(vector, fraction) + Divergence(rest),
                  'Divergence of a scalar times the transported density', 'operator_identity', (),
                  ('div(w f v) = f div(w v) + w v.grad(f)', 'Fields and velocity continuously differentiable'), family, kind='definition', predicates=guards)
        created.append(identity)
        replacements[target] = (fraction * Divergence(weight * vector) + weight * Advection(vector, fraction) + Divergence(rest)).xreplace({Divergence(weight * vector): value})
    left, right = _material_form(equation, replacements, fraction_total, weight, storage, uniform)
    if left == 0 and right == 0:
        raise MathematicsError('The result is an identity: this balance is the mass balance itself.')
    graph.add(key, left, right, 'Take the velocity out of the divergence with the mass balance', 'advective_form', (source, *created), (), family,
              kind=graph.nodes[source].kind, dependent=True, predicates=guards)
    return created


def _violated(value, vector):
    """A residual made only of data is not a condition on the solution: the data break the mass balance."""
    return value is not None and value != 0 and not value.atoms(AppliedUndef) - vector.atoms(AppliedUndef)


def _without_vectors(expression):
    """Fields of an expression, without those that only give the components of a velocity."""
    return {f for f in expression.xreplace({v: sp.Dummy() for v in expression.atoms(ChartVector)}).atoms(AppliedUndef)}


def _functions(expression):
    return {f.func for f in _without_vectors(expression)}


def _carried_functions(graph, key):
    """The fields that each given velocity carries in a balance, one set for each velocity.

    In coordinates the velocity is no longer apart, so a row written in them carries what the row before the expansion
    did. A field that a later step replaced by a relation counts as the other fields of that relation.
    """
    node = graph.nodes[key]
    scalars = {}
    for operator in node.equation.atoms(Divergence, Advection):
        rows = {operator.args[0]: operator.args[1]} if isinstance(operator, Advection) else _carried(operator.args[0])[0]
        for vector, scalar in rows.items():
            scalars.setdefault(vector, set()).update(_functions(scalar))
    if scalars:
        return list(scalars.values())
    sources = node.inputs if node.rule == 'linear_combination' else node.inputs[:1]
    found = [f for s in sources if graph.nodes[s].kind == 'balance' and isinstance(graph.nodes[s].equation, sp.Equality) for f in _carried_functions(graph, s)]
    present = {f.func for f in node.equation.atoms(AppliedUndef)}
    for relation in node.inputs[1:] if found and node.rule != 'linear_combination' else ():
        equation = graph.nodes[relation].equation
        related = _functions(equation) if isinstance(equation, sp.Equality) else set()
        found = [(fields - replaced) | (related - replaced if replaced else set()) for fields in found for replaced in [(fields & related) - present]]
    return found


# Fields that a balance contains and another law determines: the total density, the pressure and, except in the
# balances of matter, the densities of the components.
COMPANIONS = ('rho_mixture', 'p')


def _solves_for_data(graph, key, data):
    """Data of the velocity that this balance would determine, because the velocity carries no other unknown.

    A given field may accompany the unknown: rho_s(x) beside rho_i, or p(x, t) in the pressure work. A balance of data
    only is a condition on the data, and it is admitted when they satisfy it: rho_s(x) with the velocity G/rho_s(x) in
    the total mass. Without a velocity, the balance determines what it stores.
    """
    node = graph.nodes[key]
    equation, companions = node.equation, COMPANIONS if node.family == 'matter' else (*COMPANIONS, 'rho')
    moved = _carried_functions(graph, key) or [set().union(*(_functions(d.expr) for d in equation.atoms(sp.Derivative) if any(not is_coordinate(v) for v in d.variables)))]
    alone = set().union(*(f & data for f in moved if all(g in data or g.__name__.partition('__')[0] in companions for g in f)))
    given = {f for f in _without_vectors(equation) if f.func in alone}
    if not given:
        return set()
    residual = sp.expand(equation.lhs - equation.rhs, deep=False)
    if _functions(residual) <= data:
        for divergence in residual.atoms(Divergence):
            carried, rest = _carried(divergence.args[0])
            values = [_check_velocity(vector, scalar, sp.S.Zero)[0] for vector, scalar in carried.items()]
            if rest != 0 or None in values:
                return given
            residual = residual.xreplace({divergence: sp.Add(*values)})
        if sp.simplify(residual.doit()) == 0:
            return set()
    return given


def _velocity_data(graph):
    """Fields that give the velocities. A relation for a field that is itself a component adds the fields of the relation."""
    components = [c for n in graph.nodes.values() if n.rule == 'prescribed_velocity' and isinstance(n.equation.rhs, ChartVector) for c in n.equation.rhs.components]
    data = {f.func for c in components for f in c.atoms(AppliedUndef)}
    names = {c.func for c in components if isinstance(c, AppliedUndef)}
    for node in graph.nodes.values() if names else ():
        if node.rule == 'declared_relation' and isinstance(node.equation, sp.Equality) and getattr(node.equation.lhs, 'func', None) in names:
            data |= {f.func for f in node.equation.rhs.atoms(AppliedUndef)}
    return data


def _data_as_unknown(graph, created):
    """A field given as data of a velocity cannot become the unknown that the same velocity carries or that diffuses."""
    data = _velocity_data(graph)
    if not data:
        return
    for key in created:
        node, used = graph.nodes[key], set()
        if not isinstance(node.equation, sp.Equality) or node.rule == 'prescribed_velocity':
            continue
        # The potential of a flux, or the state of a heat capacity, is an unknown by itself.
        for operator in node.equation.atoms(Gradient, *((StateDifferential,) if node.rule == 'heat_capacity' else ())):
            fields = _without_vectors(operator.args[0])
            if fields and all(f.func in data for f in fields):
                used |= fields
        if node.kind == 'balance':
            used |= _solves_for_data(graph, key, data)
        if used:
            raise MathematicsError('The given velocity depends on ' + ', '.join(sorted(map(str, used))) + ', and this step makes it an unknown of a balance. The velocity would no longer be given data.')


def recheck(graph, created):
    """A density or velocity given after ``reduce_advection`` must still satisfy the mass balance that the step used."""
    _data_as_unknown(graph, created)
    for key in created:
        for predicate in graph.nodes[key].predicates:
            if not isinstance(predicate, sp.Equality) or predicate.rhs != 0 or not predicate.lhs.has(ChartVector):
                continue
            flux, storage = sp.S.Zero, sp.S.Zero
            for term in sp.Add.make_args(sp.expand(predicate.lhs, deep=False)):
                factor, rest = term.as_independent(Divergence, as_Add=False)
                if isinstance(rest, Divergence):
                    flux += factor * rest.args[0]
                else:
                    storage += term
            carried, rest = _carried(flux)
            if rest != 0 or len(carried) != 1:
                continue
            (vector, density), = carried.items()
            value, _ = _check_velocity(vector, density, storage.doit())
            if _violated(value, vector):
                raise MathematicsError('The velocity was taken out of the divergence with the balance of the total mass, and this step breaks that balance: '
                                       'd(rho)/dt + div(rho v) = ' + str(value) + '. Record this density before that step, or keep the conservative form.')


def _sign(equation, target):
    """+1 when the divergence stands on the left of residual = 0 as in d(phi)/dt + div(F)."""
    marker = sp.Dummy()
    slope = sp.diff(sp.expand((equation.lhs - equation.rhs).xreplace({target: marker}), deep=False), marker)
    if slope != 1:
        raise MathematicsError('The divergence ' + str(target) + ' is scaled in this balance. Select it before it is multiplied, divided or rearranged.')
    return slope


def _material_form(equation, replacements, fraction, weight, storage, uniform):
    """Both sides after the substitution. Storage and transport of the same scalar stay together on the left."""
    residual = (equation.lhs - equation.rhs).xreplace(replacements).doit()
    times = {v for d in (equation.lhs - equation.rhs).atoms(sp.Derivative) for v in d.variables if not is_coordinate(v)}
    if not uniform and len(times) == 1:
        time = next(iter(times))
        # d(A)/dt = w d(f)/dt + f d(w)/dt + d(B)/dt, with B = A - w f. Only exact when it removes d(w)/dt.
        rate = sp.Derivative(fraction, time, evaluate=False)
        compact = _expanded(residual - weight * sp.diff(fraction, time))
        if storage == 0 or not compact.has(*storage.atoms(sp.Derivative)):
            residual = compact + (weight * rate if fraction.has(time) else 0)
    terms = sp.Add.make_args(_expanded(residual))
    left = [t for t in terms if t.has(Advection) or any(not is_coordinate(v) for d in t.atoms(sp.Derivative) for v in d.variables)]
    return sp.Add(*left), -sp.Add(*(t for t in terms if t not in left))


def _expanded(expression):
    """Expand the algebra outside the operators, so that equal terms cancel."""
    kept = [n for n in expression.atoms(sp.Function, sp.Derivative) if isinstance(n, (sp.Derivative, Divergence, Advection, AppliedUndef))]
    marks = {n: sp.Dummy() for n in sorted(kept, key=sp.default_sort_key)}
    back = {v: k for k, v in marks.items()}

    def mark(e):
        if e in marks:
            return marks[e]
        return e.func(*(mark(a) for a in e.args)) if e.args else e
    return sp.expand(sp.cancel(sp.expand(mark(expression)))).xreplace(back)


# --- flux laws ------------------------------------------------------------------------------------------------------

def declare_flux_law(graph, key, source, flux, op, quantities, units, parse, dimension, resolver, family):
    """flux = -K grad(u), K a scalar or a symmetric tensor in the axes of a chart."""
    equation = _equation(graph, source)
    if not isinstance(flux, AppliedUndef) or not field_coordinates(flux):
        raise MathematicsError('The flux must be a field of the spatial coordinates.')
    if not any(flux in sp.Mul.make_args(t) and t.as_coeff_Mul()[1] == flux for d in equation.atoms(Divergence) for t in sp.Add.make_args(sp.expand(d.args[0], deep=False))):
        raise MathematicsError('The selected flux ' + str(flux) + ' is not a term of the divergence of the selected balance.')
    fields = {f for f in equation.atoms(AppliedUndef) if field_coordinates(f)} | {flux}
    axes = _axes(op.get('chart', 'cartesian'), fields)
    reasons = [op['reason']]
    potential = parse(op['potential'], quantities, reasons, units)
    if not _has_position(potential) or potential.has(flux, sp.Derivative, Divergence, Gradient, *CHART_TYPES):
        raise MathematicsError('The potential is a scalar field of position (a temperature, a concentration or a mass fraction), without derivatives.')
    increasing = _increasing(potential, flux, units, dimension)
    names = _with_axes(quantities, units, axes, resolver) if 'chart' in op else quantities
    q, u = dimension(flux, units), dimension(potential, units)
    if q is None:
        raise MathematicsError('Declare the unit of the flux.')
    expected = {b: q.get(b, 0) - (u or {}).get(b, 0) + (1 if b == 'L' else 0) for b in {*q, *(u or {}), 'L'}}
    expected = {b: p for b, p in expected.items() if p}
    coefficients = []
    for text in op['components']:
        value = parse(text, names, reasons, units)
        if value.has(sp.Derivative, Divergence, Gradient, *CHART_TYPES, flux):
            raise MathematicsError('A coefficient of a flux law is a property: data, a function of position or a function of the state, without derivatives or the flux itself.')
        if 'chart' in op:
            _explicit_on_axes(value, axes)
        found = dimension(value, units)
        if value != 0 and (found or {}) != expected:
            raise MathematicsError('The coefficient ' + str(value) + ' has the unit ' + _dimension_text(found) + '; this flux and potential need ' + _dimension_text(expected) + '.')
        coefficients.append(value)
    conditions = [*reasons, 'Flux linear in the gradient of one potential; no flux caused by the gradient of another field']
    dependent = sorted({str(f) for c in coefficients for f in c.atoms(AppliedUndef)} | {str(s) for c in coefficients for s in c.free_symbols if is_coordinate(s)})
    if dependent:
        conditions.append('The coefficient is taken at the local value of ' + ', '.join(dependent) + '; it stays inside the divergence')
    if family == 'matter':
        conditions.append('The flux is measured from the mass-average velocity')
        if u and not (dimension(potential, units) == {}):
            conditions.append('A gradient of concentration replaces the gradient of mass fraction only where the density of the mixture is uniform')
    if len(coefficients) == 1:
        conductivity = coefficients[0]
        if conductivity == 0:
            raise MathematicsError('A zero coefficient is not a flux law. Record the zero flux as a condition with its reason.')
        predicates, text = _positive([conductivity], 'Second law: the coefficient is positive')
        value = -conductivity * Gradient(potential)
        conditions.append('Isotropic body: the same coefficient in every direction')
    else:
        a, b, c = coefficients[:3]
        d, e, f = coefficients[3:] if len(coefficients) == 6 else (sp.S.Zero,) * 3
        if a == b == c == 0:
            raise MathematicsError('A zero tensor is not a flux law. Record the zero flux as a condition with its reason.')
        matrix = sp.Matrix([[a, d, e], [d, b, f], [e, f, c]])
        dropped = [i for i in range(3) if matrix[i, i] == 0]
        if any(matrix[i, j] != 0 for i in dropped for j in range(3)):
            raise MathematicsError('Second law: a direction with a zero coefficient cannot have cross coefficients.')
        kept = [i for i in range(3) if i not in dropped]
        # Sylvester: positive leading minors are equivalent to a positive definite tensor on the kept directions.
        diagonal = all(matrix[i, j] == 0 for i in kept for j in kept if i != j)
        minors = [matrix[i, i] for i in kept] if diagonal else [matrix.extract(kept[:n], kept[:n]).det(method='berkowitz') for n in range(1, len(kept) + 1)]
        predicates, text = _positive(list(dict.fromkeys(minors)), 'Second law: the tensor is positive definite')
        conditions.append('Symmetric tensor in the axes ' + ', '.join(axis_name(x) for x in axes) + ' of the ' + expansion.LABELS[op['chart']] + ' chart (reciprocity, without a magnetic field or rotation)')
        for i in dropped:
            conditions.append('The flux along ' + axis_name(axes[i]) + ' is neglected')
        value = -Contraction(ChartTensor(*matrix, sp.Tuple(*axes)), Gradient(potential))
    conditions.extend([*text, *increasing[1]])
    predicates = (*predicates, *increasing[0])
    graph.add(key, flux, value, 'Flux proportional to a gradient' if len(coefficients) == 1 else 'Flux law with a direction', 'flux_law', (source,), tuple(conditions), family,
              kind='constitutive', predicates=predicates)
    graph.nodes[key].source = dict(FLUX_LAW_SOURCE)
    return key


def _increasing(potential, flux, units, dimension):
    """The flux goes down the gradient of the state only when the potential increases with it."""
    fields = sorted(potential.atoms(AppliedUndef), key=sp.default_sort_key)
    marks = {f: sp.Dummy(positive=True) for f in fields}          # absolute temperatures, densities and fractions
    inside = potential.xreplace(marks)
    stray = sorted(str(s) for s in inside.free_symbols if is_coordinate(s))
    if stray:
        raise MathematicsError('The potential depends explicitly on ' + ', '.join(stray) + ': a uniform body would then have a flux. Give a function of the state.')
    own = flux.func.__name__.replace('j__', 'rho__', 1)
    state = [f for f in fields if f.func.__name__ == own] or [f for f in fields if dimension(f, units) == {'Theta': 1}] or fields
    if len(state) != 1:
        for f in state if all(dimension(f, units) == {'Theta': 1} for f in state) else ():
            if sp.simplify(sp.diff(inside, marks[f])).is_nonpositive:
                raise MathematicsError('Second law: the potential ' + str(potential) + ' decreases with ' + str(f) + ', so the flux would go from low to high.')
        return (), ['The potential increases with the state that the flux makes uniform']
    slope = sp.simplify(sp.diff(inside, marks[state[0]]))
    if slope.is_nonpositive:
        raise MathematicsError('Second law: the potential ' + str(potential) + ' decreases with ' + str(state[0]) + ', so the flux would go from low to high. Change its sign.')
    text = []
    beside = [str(f) for f in fields if f not in state]
    if beside and not (own == state[0].func.__name__ and all(b.startswith('rho_mixture__') for b in beside)):
        text = ['The flux is zero where ' + str(potential) + ' is uniform, not where ' + str(state[0]) + ' is; ' + ', '.join(beside) + ' is positive']
    if slope.is_positive:
        return (), text
    slope = slope.xreplace({m: f for f, m in marks.items()})
    if slope.atoms(AppliedUndef):
        return (), [*text, 'Second law: the potential increases with ' + str(state[0]) + ' (' + str(slope) + ' > 0) throughout the body']
    return (sp.Gt(slope, 0, evaluate=False),), text


def _explicit_on_axes(value, axes):
    """An explicit coordinate of a coefficient belongs to the chart; a field keeps the coordinates it was declared on."""
    inside = value.xreplace({f: sp.Dummy() for f in value.atoms(AppliedUndef)})
    _on_axes(inside, axes, 'A coefficient of the flux law')


def _positive(values, reason):
    """Predicates for data, statements for properties that vary, and a refusal when the sign is known to be wrong."""
    predicates, text = [], []
    for value in values:
        if value.is_nonpositive or value.is_negative:
            raise MathematicsError(reason + ', but ' + str(value) + ' is not.')
        if value.is_positive:
            continue
        if value.atoms(AppliedUndef) or _has_position(value):
            text.append(reason + ' (' + str(value) + ' > 0) throughout the body')
        else:
            predicates.append(sp.Gt(value, 0, evaluate=False))
    return tuple(predicates), text


# --- temperature --------------------------------------------------------------------------------------------------------

HEAT_CAPACITIES = {'h_specific': 'The heat capacity is the one at constant pressure', 'u_specific': 'The heat capacity is the one at constant volume, not the one at constant pressure'}


def apply_heat_capacity(graph, key, source, energy, temperature, capacity, reasons, units, dimension, family):
    """dh = c dT in the terms d(h)/dt and v.grad(h)."""
    equation = _equation(graph, source)
    if not isinstance(energy, AppliedUndef) or not field_coordinates(energy):
        raise MathematicsError('Select the specific enthalpy or internal energy of the balance, a field of position.')
    if not isinstance(temperature, AppliedUndef) or dimension(temperature, units) != {'Theta': 1} or set(temperature.args) != set(energy.args):
        raise MathematicsError('Select an absolute temperature that depends on the same coordinates and time as ' + str(energy) + '.')
    h, c = dimension(energy, units), dimension(capacity, units)
    if c is None or h is None or {b: p for b, p in {**h, 'Theta': h.get('Theta', 0) - 1}.items() if p} != c:
        raise MathematicsError('The heat capacity needs the unit of ' + str(energy) + ' per kelvin.')
    if capacity.is_nonpositive or capacity.has(sp.Derivative, Divergence, Gradient, *CHART_TYPES):
        raise MathematicsError('The heat capacity is a positive property of the fluid, without derivatives.')
    others = [str(f) for f in capacity.atoms(AppliedUndef) if f != temperature and f.args != (temperature,)]
    if others or any(s in energy.args for s in capacity.xreplace({f: sp.Dummy() for f in capacity.atoms(AppliedUndef)}).free_symbols):
        raise MathematicsError('dh = c dT holds along position and time only when c depends on the temperature alone' + ('; it depends on ' + ', '.join(others) if others else '')
                               + '. For a body of several materials keep the balance of the energy itself.')
    replacements = {}
    for node in equation.atoms(sp.Derivative, Advection):
        if isinstance(node, sp.Derivative) and node.expr == energy and len(node.variables) == 1:
            replacements[node] = capacity * sp.Derivative(temperature, node.variables[0])
        elif isinstance(node, Advection) and node.args[1] == energy:
            replacements[node] = capacity * Advection(node.args[0], temperature)
    changed = [side.xreplace(replacements) for side in (equation.lhs, equation.rhs)]
    if not replacements or any(side.has(energy) for side in changed):
        raise MathematicsError(str(energy) + ' also occurs outside d/dt and v.grad, where a heat capacity does not replace it. '
                               'Take the velocity out of the divergence with the mass balance first; or record ' + str(energy) + ' as a function of T and substitute it.')
    text = [*reasons, 'The change of the specific energy with pressure or density at constant temperature is zero or neglected: exact for an ideal gas, and for an enthalpy at uniform constant pressure or an internal energy at constant density',
            HEAT_CAPACITIES.get(energy.func.__name__.partition('__')[0], 'The heat capacity is that of the selected specific energy'),
            'Uniform composition: the enthalpy carried by the diffusion of species is zero, or is recorded as its own flux']
    predicates = ()
    if capacity.is_positive is not True:            # a varying property keeps a statement; data keep a typed condition
        if capacity.atoms(AppliedUndef):text.append('The heat capacity is positive at every temperature of the body')
        else:predicates = (sp.Gt(capacity, 0, evaluate=False),)
    graph.add(key + '.capacity', StateDifferential(energy), capacity * StateDifferential(temperature), 'Heat capacity: change of the specific energy with temperature', 'heat_capacity', (), tuple(text),
              family, kind='constitutive', predicates=predicates)
    graph.add(key, *changed, 'Write the balance with the temperature', 'substitution', (source, key + '.capacity'), (), family, kind=graph.nodes[source].kind)
    return [key + '.capacity']


# --- conditions on a named flux --------------------------------------------------------------------------------------------

TITLES = {'inlet': 'Inlet: total flux equal to what the entering stream carries', 'outlet': 'Outlet: no diffusive flux', 'closed': 'Closed side: no total flux',
          'total': 'Given total flux', 'diffusive': 'Given diffusive flux'}


def _typed_parts(flux):
    """(advective, diffusive) parts; every term must have its recorded law or velocity."""
    advective, diffusive = [], []
    for coefficient, vector in expansion.typed_vector_terms(flux, 'of the balance'):
        (advective if isinstance(vector, ChartVector) else diffusive).append(coefficient * vector)
    return sp.Add(*advective), sp.Add(*diffusive)


def _taken_out(graph, source):
    """Velocities that ``reduce_advection`` took out of the divergence of this balance or of one it comes from."""
    present = {v for a in graph.nodes[source].equation.atoms(Advection) for v in a.atoms(ChartVector)}
    pending, seen = [source], set()
    while pending and not present:
        key = pending.pop(0)
        if key in seen:
            continue
        seen.add(key)
        node = graph.nodes[key]
        if node.rule == 'advective_form':
            present = {v for a in node.equation.atoms(Advection) for v in a.atoms(ChartVector)}
        # A law or a definition may have been recorded on another form of the balance: only the balances are followed.
        pending.extend(k for k in node.inputs if graph.nodes[k].kind not in ('constitutive', 'definition', 'constraint'))
    return present


def declare_flux_condition(graph, key, source, op, quantities, units, parse, dimension, family):
    domain_id, closes = op['domains'][0], op['closes']
    domain, part, point, sign = boundary.boundary_part(graph, domain_id, op['boundary'])
    coordinate = part.coordinate
    equation = _equation(graph, source)
    velocities = _taken_out(graph, source)
    if velocities and closes in ('inlet', 'closed', 'total'):
        raise MathematicsError('The velocity of this balance is already outside the divergence, so its divergence holds only the diffusive flux. A condition on the total flux needs the '
                               'conservative form: select the balance before "Take the velocity out of the divergence". For the temperature, record there the specific energy as a function of T and substitute it.')
    _typed_parts(_flux(equation))          # before any row is added
    current, created, restated = expansion.restate_fields(graph, key, source, domain_id, family)
    flux = _flux(graph.nodes[current].equation)
    for _, vector in expansion.typed_vector_terms(flux, 'of the balance'):
        if not isinstance(vector, Gradient):
            expansion._on_chart(vector, domain, domain_id)
    advective, diffusive = _typed_parts(flux)
    unit = dimension(flux, units)

    def normal(vector):
        value = NormalComponent(vector, coordinate, point, sp.Integer(sign)) if vector != 0 else sp.S.Zero
        if value.has(NormalComponent):
            raise MathematicsError('The normal component of ' + str(vector) + ' on ' + part.name + ' is not known.')
        return value

    def given(expected, what):
        reasons.clear()
        value = parse(op['right'], quantities, reasons, units)
        if coordinate in value.free_symbols:
            raise MathematicsError(what + ' cannot depend on ' + str(coordinate) + ', the coordinate of the side.')
        outside = sorted(str(s) for s in value.free_symbols if is_coordinate(s) and s not in domain.coordinates)
        if outside:
            raise MathematicsError(what + ' depends on ' + ', '.join(outside) + ', which is not an active coordinate of the body.')
        found = dimension(value, units)
        if value != 0 and found != expected:
            raise MathematicsError(what + ' has the unit ' + _dimension_text(found) + '; it needs ' + _dimension_text(expected) + '.')
        return value
    reasons, predicates, notes = [], (), []
    if closes in ('inlet', 'outlet'):
        if advective == 0 and not velocities:
            raise MathematicsError('The balance carries nothing with a velocity, so it has no inlet or outlet. Give a value, a flux or a closed side.')
        found = advective.atoms(ChartVector) | velocities
        velocity = next(iter(found)) if len(found) == 1 else None
        if velocity is None:
            raise MathematicsError('The balance has more than one velocity.')
        speed = normal(velocity)
        if speed == 0:
            raise MathematicsError('The given velocity does not cross ' + part.name + '. Use a closed side there.')
        predicate = (sp.Le if closes == 'inlet' else sp.Ge)(speed, 0)
        if predicate is sp.S.false:
            raise MathematicsError('The given velocity ' + ('leaves' if closes == 'inlet' else 'enters') + ' the body through ' + part.name + ', so this side is not an ' + closes + '.')
        if predicate is not sp.S.true:
            predicates = (sp.Le(speed, 0, evaluate=False) if closes == 'inlet' else sp.Ge(speed, 0, evaluate=False),)
    if closes == 'inlet':
        field = quantities.get(op['symbol'])
        field = restated.get(field, field)
        if not isinstance(field, AppliedUndef) or coordinate not in field.args or not advective.has(field):
            raise MathematicsError('Select the field that the stream carries: it must occur in the advective flux of this balance.')
        value = given(dimension(field, units), 'The value in the entering stream')
        left, right = normal(advective + diffusive), normal(advective.xreplace({field: value}))
        beside = sorted(str(f) for f in advective.atoms(AppliedUndef) if f != field and coordinate in f.free_symbols)
        if beside:
            notes.append('Only ' + str(field) + ' takes the value of the entering stream; ' + ', '.join(beside) + ' keeps its value at the side of the body')
    elif closes == 'outlet':
        if diffusive == 0:
            raise MathematicsError('The balance has no diffusive flux; pure advection has no condition at an outlet.')
        left, right = normal(diffusive), sp.S.Zero
    elif closes == 'closed':
        if any(normal(v) != 0 for v in advective.atoms(ChartVector)):
            if family == 'energy':
                raise MathematicsError('The given velocity crosses ' + part.name + ', and the energy that it carries depends on the reference state, so "no total flux" has no '
                                       'physical meaning there. Use an inlet, an outlet or a diffusive flux, or a velocity that is zero on this side.')
            notes.append('The given velocity crosses this side: the fluid passes and the side holds back this quantity, as a selective membrane does')
        left, right = normal(advective + diffusive), sp.S.Zero
    elif closes == 'total':
        left, right = normal(advective + diffusive), given(unit, 'The total flux that leaves the body')
        if family == 'energy' and any(normal(v) != 0 for v in advective.atoms(ChartVector)):
            notes.append('The given value uses the same reference state as the specific energy of the balance')
    else:
        if diffusive == 0:
            raise MathematicsError('The balance has no diffusive flux.')
        left, right = normal(diffusive), given(unit, 'The diffusive flux that leaves the body')
    if left == 0:
        raise MathematicsError('The closed flux is identically zero on ' + part.name + '; the condition states nothing.')
    total = closes in ('inlet', 'closed', 'total')
    text = ['Closes the total flux, advective plus diffusive, along the outward normal:' if total else 'Closes only the diffusive flux along the outward normal:',
            math_latex(advective + diffusive if total else diffusive, graph.names),
            {'inlet': 'The value of the entering stream, carried by the velocity at this side, arrives at the body',
             'outlet': 'The advective flux leaves freely; the field at the side is not given',
             'closed': 'No net flux of this quantity crosses this side',
             'total': 'A positive value leaves the body', 'diffusive': 'A positive value leaves the body; the advective flux is not part of it'}[closes]]
    graph.add(key, left, right, TITLES[closes] + ' on ' + part.name, 'boundary_condition', (source, domain_id, *created),
              (op['reason'], *reasons, *text, *notes, boundary.location(domain_id, part, point)), family, kind='constraint', predicates=predicates)
    graph.nodes[key].source = {'kind': 'flux condition', 'closes': closes, 'flux': 'total' if total else 'diffusive'}
    return [*created, *([current] if current != source else [])]


# --- replay -----------------------------------------------------------------------------------------------------------------

def replay(graph, key, op, quantities, units, locations, parse, dimension, resolver):
    """One recorded transport operation. Returns True when it adds a premise that Solve must not ignore."""
    kind, source = op['kind'], op['sources'][0]

    def quantity(field='symbol'):
        if op[field] not in quantities:
            raise MathematicsError('Select a current quantity of the model.')
        return quantities[op[field]]
    created = []
    if kind == 'sum_components':
        created = sum_components(graph, key, op['sources'], quantity(), units, dimension, op['family'], op['reason'])
    elif kind == 'declare_velocity':
        declare_velocity(graph, key, source, quantity(), op, quantities, units, parse, dimension, resolver, op['family'])
    elif kind == 'reduce_advection':
        created = reduce_advection(graph, key, source, op['relation'], op['family'])
    elif kind == 'declare_flux_law':
        declare_flux_law(graph, key, source, quantity(), op, quantities, units, parse, dimension, resolver, op['family'])
    elif kind == 'apply_heat_capacity':
        reasons = [op['reason']]
        capacity = parse(op['coefficient'], quantities, reasons, units)
        created = apply_heat_capacity(graph, key, source, quantity(), quantity('potential'), capacity, reasons, units, dimension, op['family'])
    else:
        created = declare_flux_condition(graph, key, source, op, quantities, units, parse, dimension, op['family'])
    for identity in created:
        locations[identity] = locations.get(source, 'system')
    return kind != 'reduce_advection'
