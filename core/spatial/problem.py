"""Reading of a published spatial model as a system of balances.

Each balance is C_i du_i/dt = div(K_i grad u_i) + S_i + sum_j R_ij u_j for one
scalar field u_i (without the first term when the model is steady), with one condition alpha u + beta du/dn = gamma on each named side.
A model that depends on time also has the value of each field at the start.
The equations and conditions come from the ``spatial`` publication of the
recorded deduction, and K_i from the recorded law that relates the flux of the
balance with the gradient of its field. Nothing is added: any other form is
refused at the equation or side where it occurs.
"""
import hashlib
import json
import re
from dataclasses import dataclass
from fractions import Fraction

import sympy as sp
from sympy.core.function import AppliedUndef

from core.mathematics.operators import Divergence, Gradient
from core.mathematics.publication import ANCHORING_RULES, spatial_publication
from core.modelo.equation_workbench import _known_unit, build, unbound_context
from core.modelo.equation_manipulation import math_latex
from core.unidades import interpretar
from core.unidades.servicio import dimension_json

from .errors import SpatialError
from .expressions import FLUX, FREE, RATE, SLOPE, VALUE, Reader, as_written, symbol

ABSOLUTE = {'Theta': {'n': 1, 'd': 1}}      # the only dimension whose values have an absolute zero that affine units move


@dataclass(frozen=True)
class Condition:
    """alpha u + beta du/dn = gamma for one field on one side; n points outwards."""
    field: str
    side: str
    axis: int
    end: str            # 'lower' or 'upper'
    kind: str           # 'value', 'flux', 'closed' or 'exchange'
    alpha: sp.Expr
    beta: sp.Expr
    gamma: sp.Expr
    equation_id: str
    latex: str


@dataclass(frozen=True)
class Balance:
    """capacity d(field)/dt = div(diffusion grad field) + source + sum reaction[other] other."""
    field: str
    family: str         # of the law it was deduced from
    diffusion: sp.Expr
    source: sp.Expr
    reaction: dict      # other field -> coefficient
    law_id: str
    equation_id: str
    flux_dimension: dict
    latex: dict         # field, equation and flux law
    capacity: sp.Expr = sp.S.Zero       # zero in a steady model


@dataclass(frozen=True)
class Start:
    """The value of one field when the time begins."""
    field: str
    value: sp.Expr
    equation_id: str
    latex: str


@dataclass(frozen=True)
class Problem:
    balances: tuple
    conditions: tuple
    axes: tuple
    bounds: tuple       # ((lower, upper) in metres, exact) per axis
    symbols: dict       # datum or field -> {dimension, unit, dependsOn, positive, latex}
    absolute: frozenset  # data on an absolute scale, for which an affine unit such as degC has one meaning
    signature: str
    time: str = None    # the name of the time, or None when the model is steady
    begins: Fraction = Fraction(0)      # in seconds, exact
    starts: tuple = ()  # one Start for each balance, in the same order

    @property
    def fields(self):
        return tuple(b.field for b in self.balances)

    @property
    def data(self):
        """Names of the data the numerical system needs, in a stable order."""
        return sorted({str(s) for e in self.expressions for s in e.free_symbols} - {*self.axes, self.time})

    @property
    def expressions(self):
        return _expressions(self.balances, self.conditions, self.starts)

    @property
    def driven_in_time(self):
        """Whether a source or a condition changes with time by itself."""
        return self.time is not None and any(symbol(self.time) in e.free_symbols for e in (*(b.source for b in self.balances), *(c.gamma for c in self.conditions)))


def _expressions(balances, conditions, starts=()):
    return [*(s.value for s in starts), *(b.capacity for b in balances), *(e for b in balances for e in (b.diffusion, b.source, *b.reaction.values())), *(e for c in conditions for e in (c.alpha, c.beta, c.gamma))]


def _fail(code, path, message):
    raise SpatialError(code, path, message)


def _plain(expression, place):
    """A graph coefficient with the names the publication uses for its symbols and fields."""
    names = {}
    for atom in expression.atoms(AppliedUndef):
        if any(not isinstance(a, sp.Symbol) for a in atom.args) or len({str(a) for a in atom.args}) != len(atom.args):
            _fail('unsupported_function', place, place + ': ' + str(atom) + ' is not a field of the coordinates.')
        names[atom] = symbol(atom.func.__name__)
    plain = expression.xreplace(names)
    return plain.xreplace({s: symbol(str(s)) for s in plain.free_symbols})


def _named(expression):
    return {a.func.__name__ if isinstance(a, AppliedUndef) else str(a) for a in expression.atoms(AppliedUndef, sp.Symbol)}


def _definitions(graph, needed, unknowns, axes, time=None):
    """Recorded relations ``quantity = expression`` that reach the needed data, directly or through each other.

    A relation may have been substituted in one equation and not in another, so all of them are followed, whether or
    not the quantity is still published.
    """
    relations = {}
    for key, node in graph.nodes.items():
        zero = node.rule == 'assumption' and node.kind == 'constraint' and isinstance(node.equation, sp.Equality) and node.equation.rhs == 0
        if not (node.rule == 'declared_relation' or zero) or not isinstance(node.equation, sp.Equality):
            continue
        left = node.equation.lhs
        name = left.func.__name__ if isinstance(left, AppliedUndef) else str(left) if isinstance(left, sp.Symbol) else None
        relations.setdefault(name if name not in unknowns else None, []).append((key, node.equation))
    found, pending = {}, sorted(needed)
    while pending:
        name = pending.pop()
        if name in found or name not in relations:
            continue
        values = [(key, _plain(equation.rhs, key)) for key, equation in relations[name]]
        for key, value in values[1:]:
            if sp.simplify(values[0][1] - value) != 0:
                _fail('several_definitions', key, name + ' has two different recorded relations; undo one of them.')
        found[name] = values[0][1]
        pending += [str(s) for s in found[name].free_symbols]
        for unknown in sorted(set(unknowns) & set(map(str, found[name].free_symbols))):
            _fail('nonlinear', values[0][0], values[0][0] + ': the recorded relation makes ' + name + ' depend on the unknown ' + unknown + '. Substitute it in the balance; as a datum it cannot be given.')
    used = (set(needed) | set(found) | {str(s) for value in found.values() for s in value.free_symbols}) - {*axes, 'x', 'y', 'z', time}
    # Two relations of a quantity that nothing needs still say that their right sides are equal.
    twice = [(rows[n][0], sp.Eq(rows[0][1].rhs, rows[n][1].rhs, evaluate=False)) for name, rows in relations.items()
             if name is not None and name not in found for n in range(1, len(rows)) if sp.simplify(rows[0][1].rhs - rows[n][1].rhs) != 0]
    for key, equation in (*relations.get(None, ()), *twice):
        if _named(equation) & used:
            _fail('unapplied_relation', key, key + ': this relation restricts the data of the model but does not give one of them as "quantity = expression". Record it in that form.')
    return found


def _from_relation(graph, name, units):
    """A constant that occurs only inside a recorded relation, described as the publication describes its symbols."""
    atom = next((q for q in units if isinstance(q, sp.Symbol) and str(q) == name), None)
    if atom is None:
        _fail('unknown_unit', name, name + ' occurs only inside a recorded relation and has no declared unit; substitute that relation in the balance.')
    positive = any(isinstance(p, sp.StrictGreaterThan) and p.rhs == 0 and p.lhs == atom for node in graph.nodes.values() for p in node.predicates)
    return {'dimension': dimension_json(interpretar(units[atom])['dimension']), 'unidad': units[atom], 'dependeDe': [], 'signo': 'positivo' if positive else 'desconocido'}


def _resolved(expression, definitions, place):
    for _ in range(len(definitions) + 1):
        present = {s: definitions[str(s)] for s in expression.free_symbols if str(s) in definitions}
        if not present:
            return expression
        expression = expression.xreplace(present)
    _fail('circular_definitions', place, 'The recorded relations of ' + place + ' define each other.')


def _ancestry(graph, key):
    """The nodes an equation was deduced from. A condition or a domain only names the equation it closes, so it stops there."""
    seen, pending = set(), [key]
    while pending:
        current = pending.pop()
        if current not in seen and current in graph.nodes:
            seen.add(current)
            if graph.nodes[current].rule not in ANCHORING_RULES:
                pending.extend(graph.nodes[current].inputs)
    return seen


def _vector_gradients(expression):
    if isinstance(expression, Divergence):
        return set()
    if isinstance(expression, Gradient):
        return {expression}
    return {g for a in expression.args if isinstance(a, sp.Basic) for g in _vector_gradients(a)}


def _flux_laws(graph, key):
    """Recorded laws ``flux field = expression with a gradient`` behind an equation, without their own rewritings."""
    laws = {k for k in _ancestry(graph, key) if isinstance(graph.nodes[k].equation, sp.Equality) and isinstance(graph.nodes[k].equation.lhs, AppliedUndef)
            and _vector_gradients(graph.nodes[k].equation.rhs)}
    return sorted(k for k in laws if not (_ancestry(graph, k) - {k}) & laws)


def _flux_law(graph, equation_id, symbols):
    """(key, field, K) of the one law J = -K grad u behind a balance."""
    laws = _flux_laws(graph, equation_id)
    if not laws:
        _fail('no_flux_law', equation_id, equation_id + ': the balance was not deduced through a recorded law that relates its flux with a gradient, so its flux is unknown. Record that law in Model.')
    if len(laws) > 1:
        _fail('several_flux_laws', equation_id, equation_id + ': more than one flux law was recorded for this balance (' + ', '.join(laws) + '); use one.')
    law, right = laws[0], graph.nodes[laws[0]].equation.rhs
    gradients = _vector_gradients(right)
    if len(gradients) != 1:
        _fail('several_potentials', law, law + ': the flux depends on more than one gradient; cross effects are not executed.')
    gradient = next(iter(gradients))
    potential, factor = _plain(gradient.args[0], law), _plain(_coefficient(right, gradient, law), law)
    candidates = [str(s) for s in potential.free_symbols if symbols.get(str(s), {}).get('rol') == 'campo' and symbol(str(s)) not in sp.diff(potential, s).free_symbols and potential.subs(s, 0) == 0]
    if len(candidates) != 1:
        _fail('several_potentials', law, law + ': the flux law acts on an expression in which no single published field can be recognized.')
    field = candidates[0]
    return law, field, as_written(-factor * sp.diff(potential, symbol(field)), symbol(field))


def _coefficient(expression, gradient, law):
    mark = sp.Dummy('gradient')
    marked = expression.xreplace({gradient: mark})
    factor = sp.diff(marked, mark)
    if factor.has(mark) or sp.expand(marked - factor * mark) != 0:
        _fail('unsupported_flux', law, law + ': the flux is not proportional to a gradient.')
    return factor


def _graph(source):
    from core.modelo import leer_modelo_comun
    if not isinstance(source, dict) or set(source) not in ({'draft'}, {'modelo'}):
        _fail('invalid_request', 'request', 'Expected a draft or a modelo.')
    if 'draft' in source:
        draft = source['draft']
        if not isinstance(draft, dict) or draft.get('version') != 3:
            _fail('no_spatial_model', 'draft', 'This model has no recorded equation operations, so it publishes no spatial equation.')
        context, unbound = unbound_context(draft), True
    else:
        context, unbound = leer_modelo_comun(source['modelo']), False
    graph, final, _, units, definition, _, _ = build(context, unbound=unbound)
    return context['id'], graph, final, units, definition


def read_problem(source):
    """``(model id, Problem)`` of the current deduction, or a located refusal."""
    model_id, graph, final, units, definition = _graph(source)
    block = spatial_publication(graph, final, units, model_id=str(model_id) + '.spatial', unit_resolver=_known_unit)
    if block is None:
        _fail('no_spatial_model', 'spatial', 'The model has no equation on a declared spatial domain. Declare the domain and expand the operators in Model.')
    if block['matematico'] is None:
        finding = block['adapterFindings'][0]
        raise SpatialError(finding['code'], finding['equationId'] or 'spatial', finding['message'])
    document = block['matematico']
    signature = hashlib.sha256(json.dumps([block, definition['operations'][:definition['cursor']]], sort_keys=True).encode()).hexdigest()
    return model_id, _problem(graph, block, units, signature)


def _axes(domain, symbols):
    if domain['chart'] != 'cartesian':
        _fail('chart', domain['id'], 'The domain uses ' + domain['chart'] + ' coordinates; only Cartesian coordinates are executed.')
    axes, bounds = tuple(c['name'] for c in domain['coordinates']), []
    for row in domain['coordinates']:
        try:
            bounds.append((Fraction(row['lower']), Fraction(row['upper'])))
        except ValueError:
            _fail('unbounded_domain', domain['id'] + '.' + row['name'], 'The interval of ' + row['name'] + ' has no finite rational ends; a mesh needs both.')
    return axes, tuple(bounds)


def _problem(graph, block, units, signature):
    document = block['matematico']
    if len(block['domains']) != 1:
        _fail('several_domains', 'spatial.domains', 'One spatial domain is executed; the model declares ' + str(len(block['domains'])) + '.')
    domain = block['domains'][0]
    symbols = {s['id']: s for s in document['simbolos']}
    axes, bounds = _axes(domain, symbols)
    time = next((s for s, row in symbols.items() if row['rol'] == 'tiempo'), None)
    defined = _defined_names(graph)
    equations = [e for e in document['ecuaciones'] if not (e['izquierda']['tipo'] == 'simbolo' and e['izquierda']['id'] in defined)]
    if not equations:
        _fail('no_spatial_model', 'spatial.fieldEquations', 'The model publishes no balance on the domain.')
    laws = {e['id']: _flux_law(graph, e['id'], symbols) for e in equations}
    unknowns = [field for _, field, _ in laws.values()]
    for equation_id, (law, field, _) in laws.items():
        if unknowns.count(field) > 1:
            _fail('repeated_balance', equation_id, equation_id + ': two published balances have ' + field + ' as their unknown; one balance for each field is executed.')
        if set(symbols[field]['dependeDe']) - {time} != set(axes):
            _fail('coordinates', domain['id'], 'The domain has the coordinates ' + ', '.join(axes) + ' and ' + field + ' depends on '
                  + ', '.join(symbols[field]['dependeDe']) + '. Declare the domain on exactly the coordinates of the unknown.')
        if time is not None and time not in symbols[field]['dependeDe']:
            _fail('mixed_time', equation_id, equation_id + ': the model depends on time and ' + field + ' does not. A model is executed with every field steady or with every field changing in time.')
    varies = {name: tuple(row['dependeDe']) for name, row in symbols.items() if row['rol'] == 'campo' and name not in unknowns}
    needed = (set(symbols) | {str(s) for *_, k in laws.values() for s in k.free_symbols}) - {*unknowns, *axes, time}
    definitions = _definitions(graph, needed, unknowns, axes, time)
    definitions = {name: _resolved(value, definitions, name) for name, value in definitions.items()}
    reader = Reader(unknowns, axes, varies, time, definitions)
    names = _latex_names(graph, block)
    balances = tuple(_balance(graph, reader, e, axes, unknowns, laws[e['id']], definitions, names, units) for e in equations)
    conditions = _conditions(graph, reader, document, domain, axes, unknowns, {field: law for law, field, _ in laws.values()})
    begins, starts = _starts(graph, reader, block, balances) if time is not None else (Fraction(0), ())
    if time is not None:
        _require_constant_in_time(balances, conditions, symbol(time))
    described = {}
    for name in sorted({str(s) for e in _expressions(balances, conditions, starts) for s in e.free_symbols} - {*axes, time}) + unknowns:
        if name == 't':      # the reserved name of the time, in a model where no field depends on it
            _fail('mixed_time', 'spatial', 'A source or a condition changes with the time t, and the fields of the model are steady. Keep the dependence of the fields on t in Model, or remove t.')
        if name not in symbols:
            symbols[name] = _from_relation(graph, name, units)
        if symbols[name].get('rol') in ('coordenada', 'tiempo') or name in ('x', 'y', 'z'):
            _fail('coordinates', domain['id'], 'The equation or a condition depends on ' + name + ', which is not a coordinate of the domain. Declare the domain with it, or remove that dependence in Model.')
        row = symbols[name]
        if row['dimension'] is None:
            _fail('unknown_unit', name, name + ' has no declared unit.')
        if name not in unknowns and time is not None and time in row['dependeDe']:
            _fail('time_dependent_datum', name, name + ' depends on time and the model does not say how. Record that it does not change with time, or give it as an expression of ' + time + '.')
        described[name] = {'dimension': row['dimension'], 'unit': row['unidad'] or '1', 'dependsOn': list(row['dependeDe']), 'positive': row['signo'] == 'positivo', 'latex': names.get(name, name)}
    if set(unknowns) & {str(s) for e in _expressions(balances, conditions, starts) for s in e.free_symbols}:
        _fail('nonlinear', 'spatial', 'An unknown field occurs in a coefficient; only linear balances are executed.')
    return Problem(balances, conditions, axes, bounds, described, _absolute(described, unknowns, balances, conditions, starts), signature, time, begins, starts)


def _defined_names(graph):
    return {n.equation.lhs.func.__name__ if isinstance(n.equation.lhs, AppliedUndef) else str(n.equation.lhs) for n in graph.nodes.values()
            if n.rule == 'declared_relation' and isinstance(n.equation, sp.Equality) and isinstance(n.equation.lhs, (AppliedUndef, sp.Symbol))}


def _balance(graph, reader, equation, axes, unknowns, law, definitions, names, units):
    """K, C, S and R of m [div(K grad u) + S + sum R_j u_j - C du/dt] = 0, after checking that every term has this form."""
    place, (law_id, field, recorded) = equation['id'], law
    diffusion = _resolved(recorded, definitions, law_id)
    if {str(s) for s in diffusion.free_symbols} & set(unknowns):
        _fail('nonlinear', law_id, law_id + ': the coefficient of the flux depends on an unknown field; only linear balances are executed.')
    left, right = reader.read(equation['izquierda'], place), reader.read(equation['derecha'], place)
    form = {key: left.get(key, sp.S.Zero) - right.get(key, sp.S.Zero) for key in {*left, *right}}
    form = {key: value for key, value in form.items() if sp.cancel(value) != 0}
    if any(key[0] == SLOPE for key in form):
        _fail('advection', place, place + ': the balance has a first derivative of a field (transport by a flow); only gradient fluxes are executed.')
    others = sorted({key[1] for key in form if key[0] == FLUX} - {field})
    if others:
        _fail('cross_diffusion', place, place + ': the balance of ' + field + ' also has a flux from the gradient of ' + ', '.join(others) + '.')
    stored = sorted({key[1] for key in form if key[0] == RATE} - {field})
    if stored:
        _fail('cross_accumulation', place, place + ': the balance of ' + field + ' also has the rate of ' + ', '.join(stored) + '. One rate for each balance is executed.')
    if reader.time is not None and (RATE, field) not in form:
        _fail('no_accumulation', place, place + ': ' + field + ' depends on time, but its balance has no rate of ' + field
              + '. Keep the accumulation of this balance (relate the stored amount with ' + field + ' in Model), or record the steady state in every balance.')
    missing = [a for a in axes if (FLUX, field, a) not in form]
    if missing:
        _fail('unsupported_form', place, place + ': there is no flux term along ' + ', '.join(missing) + '.')
    ratios = [sp.cancel(sp.together(form[(FLUX, field, a)] / diffusion)) for a in axes]
    if any(sp.simplify(r - ratios[0]) != 0 for r in ratios[1:]) or any(reader.depends(ratios[0], a) for a in axes):
        _fail('flux_mismatch', place, place + ': the flux terms do not have the coefficient of the recorded flux law ('
              + law_id + ') times one constant, so the flux of the equation is not known.')

    def scaled(key):
        return as_written(form.get(key, sp.S.Zero) / ratios[0])
    flux = graph.nodes[law_id].equation.lhs
    unit = _known_unit(flux, units)
    if unit is None:
        _fail('unknown_unit', law_id, law_id + ': the flux of this law has no declared unit.')
    return Balance(field, graph.nodes[place].family, diffusion, scaled(FREE), {u: scaled((VALUE, u)) for u in unknowns if (VALUE, u) in form}, law_id, place,
                   dimension_json(interpretar(unit)['dimension']),
                   {'field': names.get(field, field), 'equation': math_latex(graph.nodes[place].equation, graph.names), 'law': math_latex(graph.nodes[law_id].equation, graph.names)},
                   -scaled((RATE, field)) if reader.time is not None else sp.S.Zero)


def _require_constant_in_time(balances, conditions, time):
    """Only the sources and the given amounts of the sides may change with time by themselves."""
    for b in balances:
        for expression in (b.capacity, b.diffusion, *b.reaction.values()):
            if time in expression.free_symbols:
                _fail('time_dependent_coefficient', b.equation_id, b.equation_id + ': a coefficient of the balance of ' + b.field + ' changes with time; only its source may.')
    for c in conditions:
        if time in c.alpha.free_symbols | c.beta.free_symbols:
            _fail('time_dependent_coefficient', c.equation_id, c.equation_id + ': the coefficient of the condition of ' + c.side + ' changes with time; only its given value or flux may.')


def _starts(graph, reader, block, balances):
    """(instant, one Start for each balance) from the recorded initial conditions."""
    document, found = block['matematico'], {}
    for condition in document['condiciones']:
        if condition['tipo'] != 'inicial':
            continue
        place = condition['ecuacion']['id']
        left, right = (reader.read(condition['ecuacion'][k], place) for k in ('izquierda', 'derecha'))
        form = {key: as_written(left.get(key, sp.S.Zero) - right.get(key, sp.S.Zero)) for key in {*left, *right}}
        form = {key: value for key, value in form.items() if value != 0}
        fields = [key for key in form if key != FREE]
        if len(fields) != 1 or fields[0][0] != VALUE:
            _fail('unsupported_condition', place, place + ': an initial condition gives the value of one field.')
        field = fields[0][1]
        if field in found:
            _fail('repeated_condition', place, field + ' has two initial conditions (' + found[field].equation_id + ' and ' + place + '); keep one.')
        found[field] = Start(field, as_written(-form.get(FREE, sp.S.Zero) / form[fields[0]]), place, math_latex(graph.nodes[place].equation, graph.names))
    for balance in balances:
        if balance.field not in found:
            _fail('missing_initial', balance.equation_id, balance.field + ' changes with time and has no initial condition. Declare its value at the start in Model.')
    lower = next(d['desde'] for d in document['dominios'] if d['variableId'] == reader.time)
    begins = Fraction(lower['valor']) if lower['tipo'] == 'numero' else Fraction(block['values'][lower['id']]['value'])
    return begins, tuple(found[b.field] for b in balances)


def _conditions(graph, reader, document, domain, axes, unknowns, laws):
    """Exactly one admissible condition for each field on each side."""
    intervals = {d['id']: d['variableId'] for d in document['dominios']}
    parts = {(p['coordinate'], p['end']): p for p in domain['parts']}
    found = {}
    for condition in document['condiciones']:
        if condition['tipo'] == 'inicial':
            continue
        place = condition['ecuacion']['id']
        axis = intervals[condition['dominioId']]
        end = 'lower' if condition['ubicacion']['extremo'] == 'desde' else 'upper'
        part = parts.get((axis, end), {'name': axis + ' ' + end, 'outwardNormal': -1 if end == 'lower' else 1})
        left, right = (reader.read(condition['ecuacion'][k], place) for k in ('izquierda', 'derecha'))
        form = {key: as_written(left.get(key, sp.S.Zero) - right.get(key, sp.S.Zero)) for key in {*left, *right}}
        form = {key: value for key, value in form.items() if value != 0}
        fields = sorted({key[1] for key in form if key != FREE})
        if not fields:
            _fail('unsupported_condition', place, place + ': the condition of ' + part['name'] + ' contains no unknown field.')
        if len(fields) > 1:
            _fail('coupled_condition', place, place + ': the condition of ' + part['name'] + ' joins ' + ' and '.join(fields) + '; one field for each condition is executed.')
        field = fields[0]
        if set(form) - {FREE, (VALUE, field), (SLOPE, field, axis)}:
            _fail('unsupported_condition', place, place + ': the condition of ' + part['name'] + ' has a term that is not ' + field + ' or its normal derivative.')
        if (field, axis, end) in found:
            _fail('repeated_condition', place, 'The side ' + part['name'] + ' has two conditions for ' + field + ' (' + found[(field, axis, end)].equation_id + ' and ' + place + '); keep one.')
        if set(_flux_laws(graph, place)) - {laws[field]}:
            _fail('several_flux_laws', place, place + ': this condition was closed with another flux law than the balance of ' + field + '. Use the same one (' + laws[field] + ').')
        alpha, beta, gamma = form.get((VALUE, field), sp.S.Zero), form.get((SLOPE, field, axis), sp.S.Zero) * part['outwardNormal'], -form.get(FREE, sp.S.Zero)
        kind = 'value' if beta == 0 else 'exchange' if alpha != 0 else 'closed' if gamma == 0 else 'flux'
        found[(field, axis, end)] = Condition(field, part['name'], axes.index(axis), end, kind, alpha, beta, gamma, place, math_latex(graph.nodes[place].equation, graph.names))
    ordered = []
    for field in unknowns:
        for axis in axes:
            for end in ('lower', 'upper'):
                if (field, axis, end) not in found:
                    name = parts.get((axis, end), {'name': axis + ' ' + end})['name']
                    _fail('missing_condition', domain['id'] + '.' + name, 'The side ' + name + ' (' + axis + ', ' + end + ' end) has no condition for ' + field
                          + '. Declare its value, its flux or an exchange with the surroundings in Model.')
                ordered.append(found[(field, axis, end)])
    if len({(c.field, c.side) for c in ordered}) != len(ordered):
        _fail('repeated_side_name', domain['id'], 'Two sides of the domain have the same name.')
    return tuple(ordered)


def _absolute(symbols, unknowns, balances, conditions, starts=()):
    """Data on an absolute scale, for which an affine unit such as degC has one meaning.

    A condition fixes u = gamma/alpha or exchanges with it. A datum of such a dimension is absolute when it is the only
    one there, with coefficient one, and occurs nowhere else; otherwise it could be a difference.
    """
    candidates = {n for n, row in symbols.items() if row['dimension'] == ABSOLUTE and n not in unknowns}
    refused = {str(s) for b in balances for e in (b.capacity, b.diffusion, b.source, *b.reaction.values()) for s in e.free_symbols}
    given = [(c.field, c.alpha, c.gamma) for c in conditions] + [(s.field, sp.S.One, s.value) for s in starts]
    refused |= {str(s) for c in conditions for e in (c.alpha, c.beta) for s in e.free_symbols}
    for field, alpha, gamma in given:
        present = {str(s) for s in gamma.free_symbols} & candidates
        if not present:
            continue
        name = symbol(sorted(present)[0])
        if alpha == 0 or len(present) > 1 or symbols[field]['dimension'] != ABSOLUTE \
                or sp.simplify(sp.diff(gamma, name) / alpha - 1) != 0 or sp.simplify(gamma.subs(name, 0)) != 0:
            refused |= present
    return frozenset(candidates - refused)


def _head(latex):
    """The symbol without the arguments that close it."""
    return re.sub(r'(\\left)?\((x|y|z|t|,|\\mathbf x| )+(\\right)?\)$', '', latex)


def _latex_names(graph, block):
    result = {}
    for row in (*block['fieldEquations'], *block['conditions']):
        for atom in graph.nodes[row['equationId']].equation.atoms(AppliedUndef, sp.Symbol):
            name = atom.func.__name__ if isinstance(atom, AppliedUndef) else str(atom)
            bare = sp.Symbol(name, real=True)
            result.setdefault(name, _head(graph.names[atom]) if atom in graph.names else math_latex(bare, graph.names))
    return result
