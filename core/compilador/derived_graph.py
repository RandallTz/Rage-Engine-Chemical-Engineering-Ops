"""Shared replay identities and typed graph data, independent of time integration."""
import hashlib
import json
import sympy as sp
from core import unidades as units
from core.mathematics import numeric_lowering
from core.mathematics.constants import si_magnitude
from core.mathematics.dimensions import dimension, parse_expression
from core.mathematics.proofs import structure
from core.numeric_bounds import NumberBoundError, admit_power
from core.modelo.equation_workbench import build, _known_unit, SOURCE_REVISION
from .compilador import NoSoportado


class LoweringError(NoSoportado):
    def __init__(self, code, message, equation_id=None):
        super().__init__(message)
        self.diagnostics = [{'code': code, 'message': message,
                             **({'equationId': equation_id} if equation_id else {})}]


def _located(lower):
    def call(arguments, expression, *args, **kwargs):
        try:
            return lower(arguments, expression, *args, **kwargs)
        except numeric_lowering.UnboundQuantity as error:
            raise LoweringError('unbound_quantity', str(error)) from error
    return call


# The compiler lowers model expressions through these two: an unbound quantity is a located rejection of the model.
lambdify_checked = _located(numeric_lowering.lambdify_checked)
lambdify_numeric = _located(numeric_lowering.lambdify_numeric)


def source_signature(model, replayed=None):
    """Pin mathematical content and unit declarations, independently of labels/data."""
    result = replayed if replayed is not None else build(model)
    payload = [SOURCE_REVISION,
        [(key, structure(node.equation), node.rule, node.inputs, node.kind,
          node.dependent, sorted(structure(p) for p in node.predicates))
         for key, node in sorted(result.graph.nodes.items())],
        sorted((structure(q), unit) for q, unit in result.units.items()),
        result.definition]
    if model.get('motores',{}).get('equilibriumReactions') is not None:
        payload.append(model['motores']['equilibriumReactions'])
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class DerivedGraph:
    def _quantity(self, key):
        if key not in self.quantities:
            raise LoweringError('missing_quantity', 'The selected quantity no longer exists: ' + key)
        return self.quantities[key]

    def _equation(self, key):
        if key not in self.graph.nodes or not isinstance(self.graph.nodes[key].equation, sp.Equality):
            raise LoweringError('missing_equation', 'Select an existing equality from Transform.', key)
        return self.graph.nodes[key]

    def _dim(self, expression):
        return dimension(expression, self.replayed.units, _known_unit) or {}

    def _unit(self, expression):
        return units.unidad_SI(self._dim(expression))

    def _datum(self, key, expected, absolute=True):
        if key not in self.model['datos']:
            raise LoweringError('missing_data', 'Missing numerical datum: ' + key)
        declaration = self.model['datos'][key]['declaracion']
        try:
            conversion = units.exact_conversion(declaration['unidad'])
            if conversion['dimension'] != expected or absolute and conversion['afin']:
                raise ValueError('Use a dimension-compatible absolute unit.')
            value = parse_expression(declaration['texto'], {})
            value = value * sp.Rational(conversion['factor']) + sp.Rational(conversion['desplazamiento'])
            if value.is_number is not True or value.is_finite is not True or value.is_real is not True:
                raise ValueError('Use a finite real constant datum.')
            return value
        except (ValueError, units.ErrorUnidad) as error:
            raise LoweringError('invalid_data', key + ': ' + str(error)) from error

    def _record_signs(self):
        """Read |q| as q or -q where a recorded domain fixes the sign of q.

        Every recorded domain of the graph is also a runtime condition of the
        run, so the magnitude is never replaced outside its premise. Only the
        rational solvers need it; the recorded equations keep their magnitude.
        """
        from core.mathematics.domains import recorded_signs
        self._bound_data_domains()
        for target, (value, _) in recorded_signs(self.graph.domains.values()).items():
            self.replacements.setdefault(target, value)

    def _bound_data_domains(self):
        """Name the recorded domain that a bound datum leaves, before the datum enters any row."""
        from core.mathematics.constants import si_magnitude
        from core.mathematics.graph import math_latex
        data = getattr(self, 'parameter_values', {})  # Dynamic systems bind a quantity to a datum symbol first.
        for key, premise in self.graph.domains.items():
            value = self.replacements.get(premise.quantity)
            if value is None:
                continue
            value = si_magnitude(data.get(value, value))
            if value.is_number and premise.allowed.contains(value) is sp.S.false:
                error = LoweringError('steady_constraint_conflict' if self.selection['version'] == 5 else 'nonlinear_domain',
                    f'The value {float(value):.12g} bound to {premise.quantity} violates its recorded domain {key}: '
                    + math_latex(premise.expression, self.graph.names) + '.', key)
                error.diagnostics[0]['equationIds'] = [key]
                raise error

    def _admit_powers(self):
        """Refuse a recorded power whose exact value, with the data in its base, is not bounded: 1.0123456^1.123456789012
        never ends. Only fractions other than a square root can be that long. A base with a state stays unevaluated."""
        data = getattr(self, 'parameter_values', {})
        for key, node in self.graph.nodes.items():
            for power in node.equation.atoms(sp.Pow):
                if power.exp.is_Rational and power.exp.q > 2 and not power.base.is_number:
                    try:
                        admit_power(si_magnitude(self._expand(power.base)).xreplace(data), power.exp)
                    except NumberBoundError as error:
                        raise LoweringError('invalid_data', f'The power {power} cannot be calculated with its data: {error}.', key) from error

    def _expand(self, expression, replacements=None):
        replacements = self.replacements if replacements is None else replacements
        previous = expression
        for _ in range(len(replacements) + 2):
            current = previous.xreplace(replacements)
            if current == previous:
                return current
            previous = current
        # Name the quantities that define each other, so the reader can find the relations to change.
        links = {q: [d for d in replacements if value.has(d)] for q, value in replacements.items()}
        def reaches(start):
            seen, frontier = set(), list(links[start])
            while frontier:
                q = frontier.pop()
                if q not in seen:
                    seen.add(q); frontier.extend(links[q])
            return start in seen
        names = ', '.join(sorted(str(q) for q in links if reaches(q)))
        raise LoweringError('cyclic_reconstruction', 'Algebraic reconstruction is cyclic; an implicit constraint needs a different compiler.'
                            + (' Quantities defined through each other: ' + names + '.' if names else ''))

