"""Reversible replacement of one recorded operation, with the operations after it kept (F4, 28 December 2026).

A recorded history is a chain: each operation signs the equations it reads. Replacing operation k therefore changes
the signatures of its consequences, and only of them. The replacement is applied in three replays:

1. the stored history replays strictly, so a history changed in any other place is still rejected;
2. operations 1 to k - 1 are kept, k is replaced, and each later operation runs again on its new input. Where the
   recorded signature no longer matches, it is pinned to the new input: after step 1, only k can be the cause;
3. the edited history replays strictly from its new signatures.

Nothing is deleted. The optional `edits` key of the definition keeps, for each edit, every operation that changed as it
was before and after, so undo restores the earlier operations exactly and redo restores the edited ones. The record is
authoring history: it takes no part in a replay, in the source signature or in a template instance.
"""
import copy
import re

from .contract import EDIT_LIMIT
from .errors import MathematicsError
from .graph import math_latex
from .proofs import structure
from .provenance import equation_signature

import sympy as sp

REJECTIONS = (ValueError, KeyError, TypeError, NotImplementedError)


def without_edits(definition):
    """The mathematical history alone."""
    return {key: value for key, value in definition.items() if key != 'edits'} if 'edits' in definition else definition


class Revision:
    """How one replay treats the operations from the replaced one on (`first`, counted from 0)."""

    def __init__(self, first):
        self.first, self.index, self.skipped = first, first, set()

    def skips(self, index):
        self.index = index
        return index in self.skipped

    def repin(self, index, operation, signatures):
        """Pin the replaced operation and the later ones that were pinned; an unsigned record stays unsigned."""
        if signatures and (index == self.first or index > self.first and 'sourceSignatures' in operation):
            operation['sourceSignatures'] = signatures


def located(position, code, message):
    error = MathematicsError(f'operation.{position}: {message}')
    error.code, error.location = code, f'operation.{position}'
    return error


def undone_cause(position, cursor):
    """What keeps an operation that is no longer applied, and how to leave it out."""
    return (f' Operation {position} is not applied: it was undone and is only kept for Redo, but an edit keeps the whole history valid.'
            ' To discard the undone operations, record a new operation in their place'
            f' (it becomes operation {cursor+1}).' if position > cursor else '')


def _failed_position(error, revision):
    named = re.fullmatch(r'operation\.(\d+)', str(getattr(error, 'location', '')))
    return int(named[1]) if named else revision.index + 1


def _receipt(result, position):
    return next((r for r in result.receipts if r.operation_id == f'operation.{position}'), None)


def _fingerprint(result, position, unit_resolver):
    receipt = _receipt(result, position)
    return ([(key, equation_signature(result.graph, key, result.units, unit_resolver)) for key, _ in receipt.after],
            [(structure(q), unit) for q, unit in receipt.declared_quantities])


def _state(result, position, unit_resolver):
    """What one operation states: its equation, the conditions it holds under and the units of its quantities."""
    receipt, key = _receipt(result, position), f'operation.{position}'
    if receipt is None:
        return None
    graph = result.graph
    if key in graph.nodes:
        equation, conditions = graph.nodes[key].equation, list(graph.conditions_for(key))
        quantities = sorted(equation.atoms(sp.Symbol, sp.core.function.AppliedUndef), key=structure)
        units = [(q, unit_resolver(q, result.units)) for q in quantities]
    else:
        units, conditions = list(receipt.declared_quantities), []
        equation = units[0][0]
    return {'latex': math_latex(equation, graph.names), 'conditions': conditions,
            'units': [math_latex(q, graph.names) + r'\;[\mathrm{' + unit + '}]' for q, unit in units if unit is not None]}


def replace_operation(replay, definition, position, operation, reason, *, unit_resolver):
    """(edited definition or None when a later operation fails, one row for the edited operation and each later one).

    `replay(definition, revision=None)` runs the shared replay on the same source.
    """
    stored, count = without_edits(definition), len(definition['operations'])
    if type(position) is not int or not 1 <= position <= definition['cursor']:
        raise MathematicsError('Select an applied operation of this history to edit.')
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
        raise MathematicsError('State the reason for this edit.')
    try:
        before = replay({**stored, 'cursor': count})
    except REJECTIONS as error:
        failed = _failed_position(error, Revision(count-1))
        if failed <= definition['cursor']:
            raise
        raise located(failed, 'edit_rejected', str(error)+undone_cause(failed, definition['cursor'])) from error
    earlier = stored['operations'][position-1]
    replacement = copy.deepcopy(operation)
    pinned = replacement.pop('sourceSignatures', None)
    if pinned is not None and pinned != _receipt(before, position).calculated_input_signatures:
        raise MathematicsError('The operation preview used different input equations. Preview the current source before recording.')
    if replacement['family'] != earlier['family']:
        raise MathematicsError('An edited operation stays in its equation family.')
    if replacement == {key: value for key, value in earlier.items() if key != 'sourceSignatures'}:
        return copy.deepcopy(definition), _rows(before, before, position, count, definition['cursor'], {}, unit_resolver)
    operations = [*stored['operations'][:position-1], replacement, *stored['operations'][position:]]
    revision, failures = Revision(position-1), {}
    while True:
        try:
            after = replay({**stored, 'operations': operations, 'cursor': count}, revision=revision)
            break
        except REJECTIONS as error:
            failed = _failed_position(error, revision)
            if failed <= position or failed in failures:
                raise
            # The rest is still reported: an operation that needs a failed one fails for lack of its input.
            failures[failed] = str(error)+undone_cause(failed, definition['cursor'])
            revision.skipped.add(failed-1)
    rows = _rows(before, after, position, count, definition['cursor'], failures, unit_resolver)
    if failures:
        return None, rows
    edited = {**copy.deepcopy(stored), 'operations': after.definition['operations']}
    replay({**edited, 'cursor': count})
    record = definition.get('edits', {'entries': [], 'cursor': 0})
    entries = copy.deepcopy(record['entries'][:record['cursor']])
    if len(entries) >= EDIT_LIMIT:
        raise MathematicsError(f'This history already keeps {EDIT_LIMIT} edits, the most it can hold.')
    changes = [{'operation': n, 'before': copy.deepcopy(old), 'after': copy.deepcopy(new)}
               for n, (old, new) in enumerate(zip(stored['operations'], edited['operations']), 1) if old != new]
    entries.append({'operation': position, 'reason': reason, 'changes': changes})
    return {**edited, 'edits': {'entries': entries, 'cursor': len(entries)}}, rows


def _rows(before, after, position, count, cursor, failures, unit_resolver):
    rows = []
    for n in range(position, count+1):
        old, new = _state(before, n, unit_resolver), _state(after, n, unit_resolver)
        if n in failures:
            status, new = 'failing', None
        else:
            same = _fingerprint(before, n, unit_resolver) == _fingerprint(after, n, unit_resolver)
            same = same and before.definition['operations'][n-1] == after.definition['operations'][n-1]
            status = 'unchanged' if same else 'edited' if n == position else 'changed'
        node = before.graph.nodes.get(f'operation.{n}')
        rows.append({'operation': n, 'title': node.title if node else 'Declared quantity', 'status': status,
                     'before': old, 'after': new, **({'undone': True} if n > cursor else {}), **({'message': failures[n]} if n in failures else {})})
    return rows


def step_edit(replay, definition, kind):
    """Undo or redo the last edit: the recorded operations return exactly as they were."""
    record = definition.get('edits')
    undo = kind == 'undo_replace'
    if not record or record['cursor'] == (0 if undo else len(record['entries'])):
        raise MathematicsError('There is no edit to '+('undo.' if undo else 'redo.'))
    entry = record['entries'][record['cursor'] - (1 if undo else 0)]
    current, target = ('after', 'before') if undo else ('before', 'after')
    updated = copy.deepcopy(definition)
    operations = updated['operations']
    if entry['operation'] > len(operations):
        raise located(entry['operation'], 'edit_not_reversible', 'The edited operation is no longer in the history.')
    later = (' Undo the operations recorded after this edit first, or edit operation '+str(entry['operation'])+' again.')
    for change in entry['changes']:
        n = change['operation']
        if n > len(operations):
            continue
        if operations[n-1] != change[current]:
            raise located(n, 'edit_not_reversible', 'This operation was recorded after the edit.'+(undone_cause(n, updated['cursor']) or later))
        operations[n-1] = copy.deepcopy(change[target])
    updated['edits']['cursor'] += -1 if undo else 1
    try:
        replay({**without_edits(updated), 'cursor': len(operations)})
    except REJECTIONS as error:
        failed = _failed_position(error, Revision(len(operations)-1))
        raise located(entry['operation'], 'edit_not_reversible', 'A later operation or the model no longer matches: '+str(error)
                      + (undone_cause(failed, updated['cursor']) or later)) from error
    return updated
