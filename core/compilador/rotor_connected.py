"""The rotor power proof on systems other than one dynamic document (F6).

`rotor_admission.Proof` reads a lowered dynamic system. Two views give it the same reading of:

- `SteadyView`: the zero-rate specialization of a document. The proof concerns the rates themselves, so the view
  isolates each rate from its recorded row, with the data as symbols, before any rate is set to zero.
- `ConnectedView`: the instances that shaft, heat and work connections join in a flowsheet. Their first laws are
  summed as if they were volumes of one document, with the connected data replaced by the relations of the
  connection. A torque or a power counted twice, dropped, or given the wrong sign in any of the instances is then
  refused by the same rule as in one document.

The views copy references and rename symbols. They never change a system, and they do no numerical work.
"""
from types import SimpleNamespace

import sympy as sp

from core.mathematics.constants import si_magnitude
from .derived_graph import DerivedGraph

Applied = sp.core.function.AppliedUndef


class SteadyView(DerivedGraph):
    def __init__(self, system):
        self.model, self.graph, self.replayed, self.time, self.states = system.model, system.graph, system.replayed, system.time, system.states
        self.parameter_symbols, self.parameter_values = {}, {}
        for index, row in enumerate(system.parameter_records):
            q, symbol = system._quantity(row['id']), sp.Symbol('datum_' + str(index), real=True)
            self.parameter_symbols[q], self.parameter_values[symbol] = symbol, si_magnitude(system.replacements[q])
        self.replacements = {**{q: value for q, value in system.replacements.items() if q not in self.states}, **self.parameter_symbols}
        self.algebraic_quantities, self.algebraic_rows = system.algebraic_quantities, system.selection['algebraic']
        self.closure_quantities = system.closures.outputs if system.closures else []
        self.rates = {}
        for row, q in zip(system.selection['states'], self.states):
            equation, derivative = self._equation(row['equationId']).equation, sp.Derivative(q, self.time)
            residual = self._expand(equation.lhs - equation.rhs).doit()
            self.rates[derivative] = -residual.xreplace({derivative: sp.S.Zero}) / sp.diff(residual, derivative)


class ConnectedView(DerivedGraph):
    def __init__(self, stages, names):
        """`stages` maps the position of an instance to its lowered system, `names` to its label in messages."""
        self.stages, self.names, self.maps = stages, names, {}
        self.time = next(iter(stages.values())).time
        self.model = {key: [row for stage in stages.values() for row in stage.model[key]] for key in ('volumenes', 'corrientes')}
        nodes, domains, units, introduced = {}, {}, {}, {}
        selected, self.states, self.algebraic_quantities, self.algebraic_rows, self.closure_quantities = [], [], [], [], []
        self.parameter_symbols, self.parameter_values, self.replacements, self.rates = {}, {}, {}, {}
        for j, stage in stages.items():
            own, name = [v['id'] for v in stage.model['volumenes']], lambda key, j=j: names[j] + ':' + key
            rename = lambda e, j=j: self.rename(j, e)
            identity = lambda key: key if any(key.startswith(family + v + '.') for v in own for family in ('energy.', 'momentum.')) else name(key)
            for key, node in stage.graph.nodes.items():
                equation = getattr(node, 'equation', None)
                if isinstance(equation, sp.Equality) and all(f.args == (stage.time,) for f in equation.atoms(Applied)):
                    nodes[identity(key)] = SimpleNamespace(equation=rename(equation), kind=node.kind)
            selected += [identity(key) for key in stage.replayed.selected if identity(key) in nodes]
            domains.update({name(key): SimpleNamespace(quantity=rename(p.quantity), domain=p.domain, allowed=p.allowed) for key, p in stage.graph.domains.items()})
            units.update({rename(q): unit for q, unit in stage.replayed.units.items() if isinstance(q, (sp.Symbol, Applied))})
            introduced.update({name(key): rename(q) for key, q in stage.replayed.introduced.items()})
            self.states += map(rename, stage.states)
            self.algebraic_quantities += map(rename, stage.algebraic_quantities)
            self.algebraic_rows += [{**row, 'equationId': identity(row['equationId'])} for row in stage.algebraic_rows]
            self.closure_quantities += map(rename, stage.closure_quantities)
            self.parameter_symbols.update({rename(q): rename(symbol) for q, symbol in stage.parameter_symbols.items()})
            self.parameter_values.update({rename(symbol): value for symbol, value in stage.parameter_values.items()})
            self.replacements.update({rename(q): rename(value) for q, value in stage.replacements.items()})
            self.rates.update({rename(d): rename(rate) for d, rate in stage.rates.items()})
        self.graph = SimpleNamespace(nodes=nodes, domains=domains)
        self.replayed = SimpleNamespace(selected=selected, units=units, introduced=introduced)

    def rename(self, j, expression):
        """Quantities named after a volume or a stream are already distinct; authored symbols and data get the name of their instance."""
        mapping, model = self.maps.setdefault(j, {self.time: self.time}), self.stages[j].model
        own = [row['id'] for key in ('volumenes', 'corrientes') for row in model[key]]
        for q in sp.sympify(expression).atoms(sp.Symbol, Applied):
            if q in mapping:
                continue
            text = q.func.__name__ if isinstance(q, Applied) else q.name
            if any(text.endswith('__' + identity) or '__' + identity + '__' in text for identity in own):
                mapping[q] = q
            else:
                text += '@' + self.names[j]
                mapping[q] = sp.Function(text, **q.func._kwargs)(*q.args) if isinstance(q, Applied) else sp.Symbol(text, **q._assumptions_orig)
        return expression.xreplace(mapping)

    def connect(self, j, datum, value):
        """The connection replaces this datum of instance j: the quantity follows a relation and is no longer data."""
        symbol = self.rename(j, datum)
        self.parameter_values.pop(symbol)
        for q in [q for q, bound in self.parameter_symbols.items() if bound == symbol]:
            del self.parameter_symbols[q]
        self.replacements[symbol] = si_magnitude(value)


def check_connected(stages, names, shafts, heats, works):
    """Prove the powers of every rotor over all the instances that its connections reach, and publish the notices there."""
    from .rotor_admission import prove, rigid_rotors
    links = [(row[a][0], row[b][0]) for rows, a, b in ((shafts, 'rotor', 'law'), (heats, 'law', 'duty'), (works, 'law', 'power')) for row in rows]
    pending = {row['rotor'][0] for row in shafts}
    while pending:
        group, size = {min(pending)}, 0
        while size != len(group):
            size = len(group)
            group |= {j for link in links if group & set(link) for j in link}
        pending -= group
        view = ConnectedView({j: stages[j] for j in sorted(group)}, names)
        for row in shafts:
            if row['rotor'][0] in group:
                (r, omega, _, _, acting), (l, _, torque, _, speed) = row['rotor'], row['law']
                if view.rename(l, speed) in view.parameter_values:      # several volumes may share one received speed
                    view.connect(l, speed, view.rename(r, omega))
                view.connect(r, acting, -view.rename(l, torque) / row['factor'])
        for row in heats:
            (l, temperature, rate), (d, duty, _, factor) = row['law'], row['duty']
            if l in group:
                view.connect(l, temperature, view.rename(d, row['temperature']))
                view.connect(d, duty, -view.rename(l, rate) / factor)
        for row in works:
            (l, rate), (d, power, _, factor) = row['law'], row['power']
            if l in group:
                view.connect(d, power, -view.rename(l, rate) / factor)
        rotors = {j: rigid_rotors(stages[j]) for j in sorted(group)}
        notices = prove(view, [rotor for found in rotors.values() for rotor in found])
        for j, found in rotors.items():
            # A single instance saw the power of a connected torque leave or enter its model; the connected notice replaces that.
            derived = stages[j].report['derivedExecution']
            derived.pop('contactPowers', None)
            rows = [row for row in notices if row['ownerId'] in found]
            if rows:
                derived['contactPowers'] = rows
