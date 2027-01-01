"""Spatial models for tests, authored through the same recorded operations as a user model.

``python tests/spatial_models.py`` rewrites the sample that the interface checks read.
"""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.balances import energy_derivation, material_derivation
from core.modelo.equation_workbench import fundamental_report

OWNER = 'dominio'
FLUX = 'heat_flux_energy__dominio(x, y, z, t)'
SOURCE = 'energy_source_density__dominio(x, y, z, t)'


def blank_draft(*energy_actions, material=()):
    energy = {'format': 'rage.energy-derivation', 'version': 1, 'volumes': {}}
    for action in ('start', 'pressure_stress', 'no_kinetic', 'no_viscous_work', 'no_body_work', *energy_actions):
        energy = energy_derivation.edit_journal(energy, OWNER, {'kind': action})
    journal = material_derivation.edit_journal({'format': 'rage.material-derivation', 'version': 1, 'volumes': {}}, OWNER, {'kind': 'start'})
    for action in material:
        if action == 'fick':        # the choice of the Model panel "Diffusion relation"
            entry = journal['volumes'][OWNER]
            state = material_derivation.replay_volume(entry)[-1]
            entry['operations'].append({'id': 'fick', 'title': 'Apply: Fick', 'changes': {'campo': {**state['campo'], 'difusion': 'fick'}}})
        else:
            journal = material_derivation.edit_journal(journal, OWNER, {'kind': action})
    return {'format': 'rage.fundamental-equations', 'version': 3, 'modelId': 'plate', 'materialJournal': journal['volumes'][OWNER], 'ports': [],
            'energyJournal': energy, 'definition': {'format': 'rage.equation-workbench', 'version': 1, 'operations': [], 'cursor': 0}}


class Deduction:
    family, flux = 'energy', FLUX
    """Local first law -> steady conduction in a Cartesian box, one recorded operation at a time."""

    def __init__(self, sizes=('20', '10'), unit='cm', source=None, conductivity='k', varying=False, steady=True, expand=True, parameters=(), axes=None,
                 chart='cartesian', divide=None, transient=False):
        """``transient``: the stored energy is u = c (T - T_ref) and T depends on time."""
        steady = steady and not transient
        self.axes = axes or ('x', 'y', 'z')[:len(sizes)]
        self.draft = blank_draft(*(() if source is not None else ('no_volume_source',)))
        self.report = fundamental_report(self.draft)
        law = [e['id'] for e in self.report['equations'] if e['family'] == 'energy' and e['current']][-1]
        row = self.op('apply_zero', sources=[law], symbol=self.q('velocity_energy__dominio(x, y, z, t)'), reason='Solid at rest')
        row = self.op('change_dependencies', sources=[row], symbol=self.q('rho_mixture__dominio(x, y, z, t)'), dependencies=[], reason='Uniform constant density')
        if steady:
            row = self.op('change_dependencies', sources=[row], symbol=self.q('u_specific__dominio(x, y, z, t)'),
                          dependencies=[self.q(a) for a in 'xyz'], reason='Steady state')
        for name, dimension in parameters:
            self.op('declare_symbol', name=name, unit=dimension)
        field = '(' + ', '.join(self.axes) + ')'
        self.temperature = 'T' + (field[:-1] + ', t)' if transient else field)
        self.op('declare_function', name='T', unit='K', dependencies=[self.q(a) for a in (*self.axes, *(['t'] if transient else []))])
        if transient:
            stored = 'u_specific__dominio(x, y, z, t)'
            for name, dimension in (('c', 'J/(kg*K)'), ('T_ref', 'K')):
                self.op('declare_symbol', name=name, unit=dimension)
            relation = self.op('declare_relation', relationKind='constitutive', left=self.q(stored), right=self.text('c') + '*(' + self.q(self.temperature) + '-' + self.text('T_ref') + ')', reason='Constant heat capacity')
            row = self.op('substitute', sources=[row], relation=relation, symbol=self.q(stored))
        if varying:
            self.op('declare_function', name='k', unit='W/(m*K)', dependencies=[self.q(a) for a in self.axes])
            conductivity = 'k' + field
        elif conductivity == 'k':
            self.op('declare_symbol', name='k', unit='W/(m*K)')
        if source is not None:
            relation = self.op('declare_relation', relationKind='constitutive', left=self.q(SOURCE), right=self.text(source), reason='Declared heat generation')
            row = self.op('substitute', sources=[row], relation=relation, symbol=self.q(SOURCE))
        self.balance = row
        self.fourier = self.op('declare_fourier_law', sources=[row], symbol=self.q(FLUX), potential=self.q(self.temperature), coefficient=self.text(conductivity), reason='Isotropic solid')
        row = self.op('substitute', sources=[row], relation=self.fourier, symbol=self.q(FLUX))
        self.domain, self.equation = self._body(row, sizes, unit, chart, expand)
        if divide:
            self.equation = self.op('divide', sources=[self.equation], right=self.text(divide))

    def _body(self, row, sizes, unit, chart='cartesian', expand=True):
        parts = [{'name': name, 'coordinate': self.q(a), 'end': end} for a, names in zip(self.axes, (('left', 'right'), ('bottom', 'top'), ('back', 'front')))
                 for name, end in zip(names, ('lower', 'upper'))]
        domain = self.op('declare_spatial_domain', sources=[row], chart=chart, coordinates=[self.q(a) for a in self.axes],
                              intervals=[{'lower': '0', 'upper': s, 'lowerOpen': False, 'upperOpen': False, 'endpointUnit': unit} for s in sizes], parts=parts, reason='Plate')
        return domain, self.op('expand_spatial_operators', sources=[row], domains=[domain]) if expand else row

    def op(self, kind, **fields):
        self.report = fundamental_report(self.draft, {'kind': 'append', 'operation': {'family': self.family, 'kind': kind, **fields}})
        self.draft['definition'] = self.report['definition']
        return 'operation.' + str(self.report['definition']['cursor'])

    def q(self, name):
        found = next((q['id'] for q in self.report['quantities'] if q['name'] == name), None)
        if found is None:
            raise KeyError(name + ' :: ' + ' | '.join(q['name'] for q in self.report['quantities']))
        return found

    def text(self, expression):
        """Replace the names of declared quantities, longest first, by their identities."""
        import re
        names = sorted((q['name'] for q in self.report['quantities'] if '__' not in q['name']), key=len, reverse=True)
        pattern = '|'.join(r'(?<![\w.])' + re.escape(n) + r'(?![\w(])' for n in names)
        return re.sub(pattern, lambda m: self.q(m.group()), expression)

    def start_at(self, value, instant='0', unit='s'):
        return self.op('declare_condition', conditionKind='initial', sources=[self.equation], domains=[self.domain], symbol=self.q(self.temperature),
                       time=self.q('t'), instant=instant, instantUnit=unit, right=self.text(value), reason='State when the time begins')

    def temperature_on(self, side, value):
        return self.op('declare_condition', conditionKind='dirichlet', sources=[self.equation], domains=[self.domain], boundary=side,
                       symbol=self.q(self.temperature), right=self.text(value), reason='Given temperature')

    def gradient_on(self, side, value='0'):
        return self.op('declare_condition', conditionKind='neumann', form='gradient', sources=[self.equation], domains=[self.domain], boundary=side,
                       symbol=self.q(self.temperature), right=self.text(value), reason='Insulated' if value == '0' else 'Given gradient')

    def _close(self, before, condition, side):
        relation = self.op('restrict_to_boundary', sources=[self.fourier], domains=[self.domain], boundary=side, form='flux')
        new = next(q['id'] for q in self.report['quantities'] if q['name'].startswith('NormalComponent(') and q['name'] not in before)
        return self.op('substitute', sources=[condition], relation=relation, symbol=new)

    def flux_on(self, side, value):
        before = {q['name'] for q in self.report['quantities']}
        condition = self.op('declare_condition', conditionKind='neumann', form='flux', sources=[self.balance], domains=[self.domain], boundary=side,
                            symbol=self.q(self.flux), right=self.text(value), reason='Given heat flux')
        return self._close(before, condition, side)

    def convection_on(self, side, coefficient='h', ambient='T_inf'):
        before = {q['name'] for q in self.report['quantities']}
        condition = self.op('declare_condition', conditionKind='robin', form='flux', sources=[self.balance], domains=[self.domain], boundary=side, symbol=self.q(self.flux),
                            potential=self.q(self.temperature), coefficient=self.text(coefficient), right=self.text(ambient), reason='Newton cooling')
        return self._close(before, condition, side)


RHO, D_I, J_I = ('%s__dominio__None(x, y, z, t)' % n for n in ('rho', 'D', 'j'))
PRODUCED, CONSUMED = ('%s__dominio__None(x, y, z, t)' % n for n in 'gc')


class Species(Deduction):
    """Local balance of a generic species with Fick's law -> steady diffusion with production and consumption."""
    family, flux = 'matter', J_I

    def __init__(self, sizes=('20', '10'), unit='cm', produced=None, consumed=None, varying=False, parameters=(), transient=False):
        self.axes = ('x', 'y', 'z')[:len(sizes)]
        self.draft = blank_draft(material=('fick', 'no_convection'))
        self.report = fundamental_report(self.draft)
        self.balance = 'matter.dominio.generic.local'
        row = 'matter.dominio.generic.terms'
        for name, dimension in parameters:
            self.op('declare_symbol', name=name, unit=dimension)
        field = '(' + ', '.join(self.axes) + ')'
        self.transient = transient
        if transient:
            field = '(x, y, z, t)' if len(sizes) == 3 else field[:-1] + ', t)'
        self.temperature = 'rho__dominio__None' + field      # the unknown, under the name the conditions of the base class use
        self.fourier = self._steady('matter.dominio.generic.fick', varying)
        row = self._steady(row, varying)
        for symbol, value in ((PRODUCED, produced), (CONSUMED, consumed)):
            if value is None:
                row = self.op('apply_zero', sources=[row], symbol=self.q(symbol), reason='None')
            else:
                value = self.text(value.replace('rho', '@')).replace('@', self.q(self.temperature))
                relation = self.op('declare_relation', relationKind='constitutive', left=self.q(symbol), right=value, reason='Declared rate')
                row = self.op('substitute', sources=[row], relation=relation, symbol=self.q(symbol))
        self.domain, self.equation = self._body(row, sizes, unit)

    def _steady(self, row, varying):
        axes = [self.q(a) for a in self.axes]
        for name, on, reason in ((RHO, axes + ([self.q('t')] if self.transient else []), 'Steady state'), (D_I, axes if varying else [], 'Property'), ('rho_mixture__dominio(x, y, z, t)', [], 'Dilute')):
            if not (name == RHO and self.transient and len(self.axes) == 3):       # nothing to reduce
                row = self.op('change_dependencies', sources=[row], symbol=self.q(name), dependencies=on, reason=reason)
        return row


def recipe(preview, cells, values=None, fields=None, regions=(), ratios=None, edges=None, time=None):
    """``time``: (duration, unit, intervals, tolerance) of a model that depends on time."""
    axes = [a['id'] for a in preview['axes']]
    cells = [cells] * len(axes) if isinstance(cells, int) else cells
    mesh = {a: {'cells': n, 'ratio': (ratios or {}).get(a, '1')} for a, n in zip(axes, cells)}
    mesh.update({a: {'edges': row, 'unit': 'm'} for a, row in (edges or {}).items()})
    chosen = {} if time is None else {'time': dict(zip(('duration', 'unit', 'intervals', 'tolerance'), (str(time[0]), time[1], time[2], str(time[3]))))}
    return {'format': 'rage.spatial-execution', 'version': 2 if time else 1, **chosen, 'sourceSignature': preview['sourceSignature'], 'mesh': mesh,
            'regions': [{'id': i, 'name': i, 'unit': 'cm', 'box': box} for i, box in regions],
            'values': {n: {'text': repr(v) if not isinstance(v, str) else v, 'unit': u} for n, (v, u) in (values or {}).items()},
            'fields': {n: {'unit': u, 'background': b, 'regions': r} for n, (b, r, u) in (fields or {}).items()}}


def cell_means(result, exact):
    """The mean of ``exact(*coordinates)`` in each cell of the mesh of a result, by eight Gauss points in each direction."""
    nodes, weights = np.polynomial.legendre.leggauss(8)
    edges = [np.array(a['edges']) for a in result['procedencia']['spatial']['axes']]
    places = [((e[:-1] + e[1:]) / 2)[:, None] + np.diff(e)[:, None] * nodes / 2 for e in edges]
    values = np.asarray(exact(*np.meshgrid(*(p.ravel() for p in places), indexing='ij')), dtype=float)
    for axis, p in enumerate(places):
        values = np.moveaxis(np.moveaxis(values, axis, -1).reshape(*np.delete(values.shape, axis), *p.shape) @ weights / 2, -1, axis)
    return values


SAMPLE = ROOT / 'frontend' / 'testing' / 'spatialExecution.json'


def interface_sample():
    """A small plate with every kind of condition: what Python answers to the interface at each workspace."""
    from core.spatial import prepare, resolve
    model = Deduction(source='S_0', varying=True, parameters=(('S_0', 'W/m3'), ('T_w', 'K'), ('T_inf', 'K'), ('h', 'W/(m2*K)'), ('q_w', 'W/m2')))
    keep = ('definition', 'equations', 'quantities', 'spatial')
    before = {k: model.report[k] for k in keep}
    model.temperature_on('left', 'T_w')
    model.gradient_on('right')
    model.flux_on('bottom', '-q_w')
    model.convection_on('top', 'h')
    empty = prepare({'draft': model.draft, 'spatialExecution': None})
    chosen = recipe(empty, [5, 4], {'S_0': (50000, 'W/m3'), 'T_w': (80, 'degC'), 'T_inf': (25, 'degC'), 'h': (40, 'W/(m2*K)'), 'q_w': (3000, 'W/m2')},
                    {'k': ('200', {'steel': '15'}, 'W/(m*K)')}, regions=[('steel', {'x': ['12', '20'], 'y': ['0', '10']})])
    request = {'draft': model.draft, 'spatialExecution': chosen}
    return {'draft': model.draft, 'before': before, 'recorded': model.draft['definition']['operations'][before['definition']['cursor']:],
            'preview': empty, 'meshPreview': prepare(request), 'recipe': chosen, 'result': resolve(request), 'species': species_sample(keep), 'transient': transient_sample(keep)}


def species_sample(keep):
    """A species that is consumed in a box: another physics and a third coordinate through the same interface."""
    from core.spatial import prepare, resolve
    model = Species(sizes=('4', '3', '2'), consumed='k_r*rho', parameters=(('k_r', '1/s'), ('c_w', 'kg/m3'), ('c_inf', 'kg/m3'), ('h_m', 'm/s'), ('j_w', 'kg/(m2*s)')))
    before = {k: model.report[k] for k in keep}
    model.temperature_on('left', 'c_w')
    model.flux_on('bottom', '-j_w')
    model.convection_on('top', 'h_m', 'c_inf')
    for side in ('right', 'back', 'front'):
        model.gradient_on(side)
    chosen = recipe(prepare({'draft': model.draft, 'spatialExecution': None}), [4, 3, 2], {'k_r': (1e-3, '1/s'), 'c_w': (2, 'kg/m3'), 'c_inf': (1, 'kg/m3'), 'h_m': (1e-4, 'm/s'),
                                                                                      'j_w': (1e-5, 'kg/(m2*s)'), 'D__dominio__None': (1e-6, 'm2/s')})
    request = {'draft': model.draft, 'spatialExecution': chosen}
    return {'before': before, 'recorded': model.draft['definition']['operations'][before['definition']['cursor']:], 'meshPreview': prepare(request), 'result': resolve(request)}


def transient_sample(keep):
    """The plate that starts cold and is heated by a side that changes with time."""
    from core.spatial import prepare, resolve
    model = Deduction(transient=True, parameters=(('T_w', 'K'), ('T_0', 'K'), ('T_inf', 'K'), ('h', 'W/(m2*K)'), ('tau', 's'), ('q_w', 'W/m2')))
    before = {k: model.report[k] for k in keep}
    model.temperature_on('left', 'T_w')
    model.gradient_on('right')
    model.flux_on('bottom', '-q_w*(1-exp(-t/tau))')
    model.convection_on('top', 'h')
    model.start_at('T_0')
    empty = prepare({'draft': model.draft, 'spatialExecution': None})
    chosen = recipe(empty, [5, 4], {'k': (15, 'W/(m*K)'), 'c': (500, 'J/(kg*K)'), 'rho_mixture__dominio': (7800, 'kg/m3'), 'T_w': (80, 'degC'), 'T_0': (20, 'degC'), 'T_inf': (25, 'degC'), 'h': (40, 'W/(m2*K)'),
                                    'tau': (2, 'min'), 'q_w': (3000, 'W/m2')}, time=(20, 'min', 4, 1e-5))
    request = {'draft': model.draft, 'spatialExecution': chosen}
    return {'draft': model.draft, 'before': before, 'recorded': model.draft['definition']['operations'][before['definition']['cursor']:], 'preview': empty, 'meshPreview': prepare(request), 'recipe': chosen, 'result': resolve(request)}


def body_draft():
    """A box with a hot side, a cooled side and closed ones, for verify_spatial_screen.mjs."""
    model = Deduction(sizes=('20', '10', '10'), parameters=(('T_w', 'K'), ('T_inf', 'K'), ('h', 'W/(m2*K)')))
    model.temperature_on('left', 'T_w')
    model.convection_on('right')
    for side in ('bottom', 'top', 'back', 'front'):
        model.gradient_on(side)
    return model.draft


if __name__ == '__main__':
    if sys.argv[1:] == ['--body']:
        print(json.dumps(body_draft(), ensure_ascii=False))
    else:
        SAMPLE.write_text(json.dumps(interface_sample(), ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf8', newline='\n')
