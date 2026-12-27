"""Equivariant rebinding of a fully verified shared-operation replay.

This is invoked only while constructing an instance, never by trusting an
imported provenance claim. Bijections preserve algebraic operations, units,
domains and branches. Every target input signature is recomputed.
"""
from copy import deepcopy
from dataclasses import replace

import sympy as sp
from sympy.logic.boolalg import Boolean, BooleanAtom, BooleanFunction

from core.mathematics.graph import math_latex
from core.mathematics.provenance import equation_signature
from core.mathematics.session import ReplayResult


def rename_structure(value, replacements):
    """Rename quantities without evaluating any recorded condition.

    Validity conditions are signed exactly as recorded, unevaluated. A plain
    `xreplace` rebuilds a condition with its evaluating constructor, so a guard
    that SymPy can decide, such as exp(b*T) != 0 for real b*T, would collapse to
    `true` and the renamed equation would no longer carry the signature of its
    own replay (F4 finding W-3). A rename never decides a condition.
    """
    if isinstance(value, BooleanAtom):
        return value
    if isinstance(value, (sp.core.relational.Relational, sp.Contains, BooleanFunction)):
        return value.func(*(rename_structure(arg, replacements) for arg in value.args), evaluate=False)
    renamed = value.xreplace(replacements)
    if isinstance(value, Boolean) and isinstance(renamed, BooleanAtom):
        raise ValueError('The identity map would evaluate a recorded validity condition.')
    return renamed


def source_labels(model):
    """Display labels of the model's own source graph, built on first use only."""
    labels = []

    def names():
        if not labels:
            from .equation_workbench import _source_graph
            labels.append(_source_graph(deepcopy(model))[0].names)
        return labels[0]
    return names


def rename_node(node, expression, equation_id, names, target_names):
    """One graph node under the identity map, including its typed conditions.

    A domain premise signs its own typeset membership as a condition, and the
    display label of a stream or volume quantity may spell its identity. That
    text is regenerated from the renamed premise with the labels of the
    target's own source graph (`target_names`, called only when needed).
    """
    equation = expression(node.equation)
    assumptions = node.assumptions
    if node.rule == 'domain_assumption' and equation != node.equation:
        recorded = math_latex(node.equation, names)
        if recorded in assumptions:
            spelled = math_latex(equation, target_names())
            assumptions = tuple(spelled if text == recorded else text for text in assumptions)
    return replace(node, equation=equation, assumptions=assumptions,
                   inputs=tuple(equation_id(key) for key in node.inputs),
                   predicates=tuple(expression(p) for p in node.predicates),
                   branches=tuple((expression(eq), admitted) for eq, admitted in node.branches))


def bind_replay(source, definition, expression, equation_id, quantity_ids, owners, unit_resolver, target_names):
    graph = deepcopy(source.graph)
    graph.names = {expression(q):name for q,name in source.graph.names.items()}
    graph.nodes = {equation_id(key):rename_node(node,expression,equation_id,source.graph.names,target_names)
        for key,node in source.graph.nodes.items()}
    graph.domains = {equation_id(key):replace(domain,quantity=expression(domain.quantity),
        scale=expression(domain.scale),
        lower=expression(domain.lower) if hasattr(domain.lower,'xreplace') else domain.lower,
        upper=expression(domain.upper) if hasattr(domain.upper,'xreplace') else domain.upper)
        for key,domain in source.graph.domains.items()}
    units = {expression(q):unit for q,unit in source.units.items()}
    receipts = []
    for receipt in source.receipts:
        inputs = {equation_id(key):equation_signature(graph,equation_id(key),units,unit_resolver)
                  for key in receipt.calculated_input_signatures}
        receipts.append(replace(receipt,input_signatures=inputs,calculated_input_signatures=inputs,
            conditions=tuple(dict.fromkeys(condition for key,_ in receipt.after
                for condition in graph.conditions_for(equation_id(key)))),
            before=tuple((equation_id(key),expression(eq)) for key,eq in receipt.before),
            after=tuple((equation_id(key),expression(eq)) for key,eq in receipt.after),
            declared_quantities=tuple((expression(q),unit) for q,unit in receipt.declared_quantities),
            branches=tuple((expression(eq),admitted) for eq,admitted in receipt.branches),
            validity_predicates=tuple(expression(p) for p in receipt.validity_predicates),
            signature_status='pinned' if inputs else receipt.signature_status))
    return ReplayResult(graph,[equation_id(k) for k in source.selected],
        {equation_id(k):owners.get(v,v) for k,v in source.owners.items()},units,deepcopy(definition),
        source.requires_lowering,{quantity_ids.get(k,k):expression(q) for k,q in source.introduced.items()},tuple(receipts))
