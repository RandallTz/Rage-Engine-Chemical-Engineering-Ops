"""Reading of a published spatial model as one steady conduction problem.

The equation, the source and every side condition come from the ``spatial``
publication of the recorded deduction; the physical heat flux comes from its
``fourier_law`` node. Nothing is added: a form that is not steady linear
isotropic conduction is refused at the equation or side where it occurs.
"""
import hashlib
import json
from dataclasses import dataclass
from fractions import Fraction

import sympy as sp
from sympy.core.function import AppliedUndef

from core.mathematics.operators import Gradient
from core.mathematics.publication import spatial_publication
from core.modelo.equation_workbench import _known_unit, build, unbound_context
from core.modelo.equation_manipulation import math_latex
from core.unidades import interpretar
from core.unidades.servicio import dimension_json

from .errors import SpatialError
from .expressions import FREE, VALUE, Reader, symbol

EXECUTED_DIMENSIONS = 2


@dataclass(frozen=True)
class Side:
    """alpha T + beta dT/dn = gamma on one side; n points outwards."""
    id: str
    axis: int
    end: str            # 'lower' or 'upper'
    kind: str           # 'temperature', 'flux', 'insulated' or 'convection'
    alpha: sp.Expr
    beta: sp.Expr
    gamma: sp.Expr
    equation_id: str
    latex: str


@dataclass(frozen=True)
class Problem:
    unknown: str
    axes: tuple
    bounds: tuple       # ((lower, upper) in metres, exact) per axis
    conductivity: sp.Expr
    source: sp.Expr
    sides: tuple
    symbols: dict       # id -> {dimension, unit, dependsOn, positive, latex}
    absolute: frozenset  # data that enter as an absolute temperature
    signature: str
    equation_id: str
    latex: dict

    @property
    def data(self):
        """Names of the data the numerical system needs, in a stable order."""
        used = set()
        for expression in (self.conductivity, self.source, *(e for s in self.sides for e in (s.alpha, s.beta, s.gamma))):
            used |= {str(s) for s in expression.free_symbols}
        return sorted(used - set(self.axes))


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


def _definitions(graph, needed, unknown, axes):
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
        relations.setdefault(name if name != unknown else None, []).append((key, node.equation))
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
        if unknown in map(str, found[name].free_symbols):
            _fail('nonlinear', values[0][0], values[0][0] + ': the recorded relation makes ' + name + ' depend on the unknown ' + unknown + '. Substitute it in the balance; as a datum it cannot be given.')
    used = (set(needed) | set(found) | {str(s) for value in found.values() for s in value.free_symbols}) - {*axes, 'x', 'y', 'z'}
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
    seen, pending = set(), [key]
    while pending:
        current = pending.pop()
        if current not in seen and current in graph.nodes:
            seen.add(current)
            pending.extend(graph.nodes[current].inputs)
    return seen


def _fourier(graph, equations, conditions):
    """(key, unknown, conductivity) of the one recorded Fourier law behind the published equations and conditions."""
    def behind(rows):
        return {k for e in rows for k in _ancestry(graph, e['id']) if graph.nodes[k].rule == 'fourier_law'}
    laws = sorted(behind(equations))
    place = equations[0]['id'] if equations else 'spatial.fieldEquations'
    if not laws:
        _fail('no_fourier_law', place, place + ": the equation was not deduced through Fourier's law, so its heat flux is unknown. Record it in Model.")
    if len(laws) > 1:
        _fail('several_fourier_laws', place, place + ": more than one Fourier's law was recorded; one conductivity per model is executed.")
    for condition in conditions:
        if behind([condition]) - {laws[0]}:
            _fail('several_fourier_laws', condition['id'], condition['id'] + ": this condition was closed with another Fourier's law than the balance. Use the same one (" + laws[0] + ').')
    right = graph.nodes[laws[0]].equation.rhs
    gradient = next(iter(right.atoms(Gradient)))
    potential = gradient.args[0]
    if not isinstance(potential, AppliedUndef):
        _fail('several_unknowns', laws[0], laws[0] + ': the Fourier law acts on an expression instead of one temperature field.')
    return laws[0], potential.func.__name__, _plain(-right.xreplace({gradient: sp.S.One}), laws[0])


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
    return model_id, _problem(graph, block, document, units, signature)


def _problem(graph, block, document, units, signature):
    if len(block['domains']) != 1:
        _fail('several_domains', 'spatial.domains', 'One spatial domain is executed; the model declares ' + str(len(block['domains'])) + '.')
    domain = block['domains'][0]
    if domain['chart'] != 'cartesian':
        _fail('chart', domain['id'], 'The domain uses ' + domain['chart'] + ' coordinates; only Cartesian coordinates are executed.')
    symbols = {s['id']: s for s in document['simbolos']}
    time = next((s for s, row in symbols.items() if row['rol'] == 'tiempo'), None)
    if time is not None or any(c['tipo'] == 'inicial' for c in document['condiciones']):
        _fail('transient', 'spatial', 'The model depends on time; only steady models are executed in space. Record the steady state in Model.')
    law, unknown, recorded = _fourier(graph, document['ecuaciones'], [c['ecuacion'] for c in document['condiciones']])
    if symbols.get(unknown, {}).get('rol') != 'campo':
        _fail('several_unknowns', law, law + ': the temperature of the Fourier law does not occur in the published equation.')
    axes = tuple(c['name'] for c in domain['coordinates'])
    if set(symbols[unknown]['dependeDe']) != set(axes):
        _fail('coordinates', domain['id'], 'The domain has the coordinates ' + ', '.join(axes) + ' and ' + unknown + ' depends on '
              + ', '.join(symbols[unknown]['dependeDe']) + '. Declare the domain on exactly the coordinates of the unknown.')
    if symbols[unknown]['dimension'] != {'Theta': {'n': 1, 'd': 1}}:
        _fail('unknown_quantity', unknown, 'The unknown ' + unknown + ' is not a temperature; heat conduction is the only executed spatial model.')
    bounds = []
    for row in domain['coordinates']:
        try:
            bounds.append((Fraction(row['lower']), Fraction(row['upper'])))
        except ValueError:
            _fail('unbounded_domain', domain['id'] + '.' + row['name'], 'The interval of ' + row['name'] + ' has no finite rational ends; a mesh needs both.')
    varies = {name: tuple(row['dependeDe']) for name, row in symbols.items() if row['rol'] == 'campo' and name != unknown}
    definitions = _definitions(graph, (set(symbols) | {str(s) for s in recorded.free_symbols}) - {unknown, *axes}, unknown, axes)
    definitions = {name: _resolved(value, definitions, name) for name, value in definitions.items()}
    reader = Reader(unknown, axes, varies, time, definitions)
    equations = []
    for equation in document['ecuaciones']:
        left = equation['izquierda']
        if left['tipo'] == 'simbolo' and left['id'] in definitions:
            continue
        equations.append(equation)
    if len(equations) != 1:
        _fail('several_equations', 'spatial.fieldEquations', 'One balance is executed; the model publishes ' + str(len(equations)) + ' field equations: '
              + ', '.join(e['id'] for e in equations) + '.')
    conductivity = _resolved(recorded, definitions, law)
    if symbol(unknown) in conductivity.free_symbols:
        _fail('temperature_dependent', law, law + ': the conductivity depends on the temperature.')
    source = _source(reader, equations[0], axes, conductivity, law)
    names = _latex_names(graph, block)
    sides = _sides(graph, reader, document, domain, axes)
    problem_symbols = {}
    expressions = (conductivity, source, *(e for s in sides for e in (s.alpha, s.beta, s.gamma)))
    for name in sorted({str(s) for e in expressions for s in e.free_symbols} - set(axes)):
        if name not in symbols:
            symbols[name] = _from_relation(graph, name, units)
        if symbols[name].get('rol') in ('coordenada', 'tiempo') or name in ('x', 'y', 'z'):
            _fail('coordinates', domain['id'], 'The equation or a condition depends on ' + name + ', which is not a coordinate of the domain. Declare the domain with it, or remove that dependence in Model.')
        row = symbols[name]
        if row['dimension'] is None:
            _fail('unknown_unit', name, name + ' has no declared unit.')
        problem_symbols[name] = {'dimension': row['dimension'], 'unit': row['unidad'] or '1', 'dependsOn': list(row['dependeDe']),
                                 'positive': row['signo'] == 'positivo', 'latex': names.get(name, name)}
    latex = {'unknown': names.get(unknown, unknown), 'equation': math_latex(graph.nodes[equations[0]['id']].equation, graph.names),
             'fourier': math_latex(graph.nodes[law].equation, graph.names)}
    return Problem(unknown, axes, tuple(bounds), conductivity, source, sides, problem_symbols,
                   _absolute(problem_symbols, conductivity, source, sides), signature, equations[0]['id'], latex)


def _source(reader, equation, axes, conductivity, law):
    """S of m [div(k grad T) + S] = 0, after checking that every term has this form."""
    place = equation['id']
    left, right = reader.read(equation['izquierda'], place), reader.read(equation['derecha'], place)
    form = {key: left.get(key, sp.S.Zero) - right.get(key, sp.S.Zero) for key in {*left, *right}}
    form = {key: value for key, value in form.items() if sp.cancel(value) != 0}
    if VALUE in form:
        _fail('source_depends_on_temperature', place, place + ': a term is proportional to the temperature itself; a source must be independent of it.')
    if any(key[0] == 'slope' for key in form if isinstance(key, tuple)):
        _fail('convection', place, place + ': the balance has a first derivative of the temperature (convection); only conduction is executed.')
    missing = [a for a in axes if ('flux', a) not in form]
    if missing:
        _fail('unsupported_form', place, place + ': there is no conduction term along ' + ', '.join(missing) + '.')
    ratios = [sp.cancel(sp.together(form[('flux', a)] / conductivity)) for a in axes]
    if any(sp.simplify(r - ratios[0]) != 0 for r in ratios[1:]) or any(reader.depends(ratios[0], a) for a in axes):
        _fail('conductivity_mismatch', place, place + ': the conduction terms do not have the conductivity of the recorded Fourier law ('
              + law + ') times one constant, so the heat flux of the equation is not known.')
    return sp.cancel(sp.together(form.get(FREE, sp.S.Zero) / ratios[0]))


def _sides(graph, reader, document, domain, axes):
    intervals = {d['id']: d['variableId'] for d in document['dominios']}
    parts = {(p['coordinate'], p['end']): p for p in domain['parts']}
    found = {}
    for condition in document['condiciones']:
        place = condition['ecuacion']['id']
        axis = intervals[condition['dominioId']]
        end = 'lower' if condition['ubicacion']['extremo'] == 'desde' else 'upper'
        part = parts.get((axis, end), {'name': axis + ' ' + end, 'outwardNormal': -1 if end == 'lower' else 1})
        if (axis, end) in found:
            _fail('repeated_condition', place, 'The side ' + part['name'] + ' has two conditions (' + found[(axis, end)].equation_id + ' and ' + place + '); keep one.')
        left, right = (reader.read(condition['ecuacion'][k], place) for k in ('izquierda', 'derecha'))
        form = {key: sp.expand(left.get(key, sp.S.Zero) - right.get(key, sp.S.Zero)) for key in {*left, *right}}
        form = {key: value for key, value in form.items() if value != 0}
        if set(form) - {FREE, VALUE, ('slope', axis)}:
            _fail('unsupported_condition', place, place + ': the condition of ' + part['name'] + ' has a term that is not the temperature or its normal derivative.')
        alpha, beta, gamma = form.get(VALUE, sp.S.Zero), form.get(('slope', axis), sp.S.Zero) * part['outwardNormal'], -form.get(FREE, sp.S.Zero)
        if alpha == 0 and beta == 0:
            _fail('unsupported_condition', place, place + ': the condition of ' + part['name'] + ' does not contain the temperature.')
        kind = 'temperature' if beta == 0 else 'convection' if alpha != 0 else 'insulated' if gamma == 0 else 'flux'
        found[(axis, end)] = Side(part['name'], axes.index(axis), end, kind, alpha, beta, gamma, place, math_latex(graph.nodes[place].equation, graph.names))
    ordered = []
    for axis in axes:
        for end in ('lower', 'upper'):
            if (axis, end) not in found:
                name = parts.get((axis, end), {'name': axis + ' ' + end})['name']
                _fail('missing_condition', domain['id'] + '.' + name, 'The side ' + name + ' (' + axis + ', ' + end + ' end) has no condition. Declare its temperature, heat flux or convection in Model.')
            ordered.append(found[(axis, end)])
    if len({s.id for s in ordered}) != len(ordered):
        _fail('repeated_side_name', domain['id'], 'Two sides of the domain have the same name.')
    return tuple(ordered)


def _absolute(symbols, conductivity, source, sides):
    """Data that are absolute temperatures, for which an affine unit such as degC has one meaning.

    A side condition fixes T = gamma/alpha or exchanges with it. A datum of dimension temperature is absolute when it is
    the only one there, with coefficient one, and occurs nowhere else; otherwise it could be a difference.
    """
    candidates = {n for n, row in symbols.items() if row['dimension'] == {'Theta': {'n': 1, 'd': 1}}}
    refused = {str(s) for e in (conductivity, source) for s in e.free_symbols}
    for side in sides:
        refused |= {str(s) for e in (side.alpha, side.beta) for s in e.free_symbols}
        present = {str(s) for s in side.gamma.free_symbols} & candidates
        if not present:
            continue
        if side.alpha == 0 or len(present) > 1:
            refused |= present
        elif sp.simplify(sp.diff(side.gamma, symbol(next(iter(present)))) / side.alpha - 1) != 0 \
                or sp.simplify(side.gamma.subs(symbol(next(iter(present))), 0)) != 0:
            refused |= present
    return frozenset(candidates - refused)


def _latex_names(graph, block):
    result = {}
    for row in (*block['fieldEquations'], *block['conditions']):
        for atom in graph.nodes[row['equationId']].equation.atoms(AppliedUndef, sp.Symbol):
            name = atom.func.__name__ if isinstance(atom, AppliedUndef) else str(atom)
            bare = sp.Symbol(name, real=True)
            result.setdefault(name, graph.names[atom] if atom in graph.names else math_latex(bare, graph.names))
    return result
