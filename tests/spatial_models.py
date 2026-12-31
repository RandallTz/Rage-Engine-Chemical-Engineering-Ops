"""Spatial models for tests, authored through the same recorded operations as a user model.

``python tests/spatial_models.py`` rewrites the sample that the interface checks read.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.balances import energy_derivation, material_derivation
from core.modelo.equation_workbench import fundamental_report

OWNER = 'dominio'
FLUX = 'heat_flux_energy__dominio(x, y, z, t)'
SOURCE = 'energy_source_density__dominio(x, y, z, t)'


def blank_draft(*energy_actions):
    energy = {'format': 'rage.energy-derivation', 'version': 1, 'volumes': {}}
    for action in ('start', 'pressure_stress', 'no_kinetic', 'no_viscous_work', 'no_body_work', *energy_actions):
        energy = energy_derivation.edit_journal(energy, OWNER, {'kind': action})
    material = material_derivation.edit_journal({'format': 'rage.material-derivation', 'version': 1, 'volumes': {}}, OWNER, {'kind': 'start'})
    return {'format': 'rage.fundamental-equations', 'version': 3, 'modelId': 'plate', 'materialJournal': material['volumes'][OWNER], 'ports': [],
            'energyJournal': energy, 'definition': {'format': 'rage.equation-workbench', 'version': 1, 'operations': [], 'cursor': 0}}


class Deduction:
    """Local first law -> steady conduction in a Cartesian box, one recorded operation at a time."""

    def __init__(self, sizes=('20', '10'), unit='cm', source=None, conductivity='k', varying=False, steady=True, expand=True, parameters=(), axes=None,
                 chart='cartesian', divide=None):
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
        self.temperature = 'T' + field
        self.op('declare_function', name='T', unit='K', dependencies=[self.q(a) for a in self.axes])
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
        parts = [{'name': name, 'coordinate': self.q(a), 'end': end} for a, names in zip(self.axes, (('left', 'right'), ('bottom', 'top'), ('back', 'front')))
                 for name, end in zip(names, ('lower', 'upper'))]
        self.domain = self.op('declare_spatial_domain', sources=[row], chart=chart, coordinates=[self.q(a) for a in self.axes],
                              intervals=[{'lower': '0', 'upper': s, 'lowerOpen': False, 'upperOpen': False, 'endpointUnit': unit} for s in sizes], parts=parts, reason='Plate')
        self.equation = self.op('expand_spatial_operators', sources=[row], domains=[self.domain]) if expand else row
        if divide:
            self.equation = self.op('divide', sources=[self.equation], right=self.text(divide))

    def op(self, kind, **fields):
        self.report = fundamental_report(self.draft, {'kind': 'append', 'operation': {'family': 'energy', 'kind': kind, **fields}})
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
                            symbol=self.q(FLUX), right=self.text(value), reason='Given heat flux')
        return self._close(before, condition, side)

    def convection_on(self, side, coefficient='h', ambient='T_inf'):
        before = {q['name'] for q in self.report['quantities']}
        condition = self.op('declare_condition', conditionKind='robin', form='flux', sources=[self.balance], domains=[self.domain], boundary=side, symbol=self.q(FLUX),
                            potential=self.q(self.temperature), coefficient=self.text(coefficient), right=self.text(ambient), reason='Newton cooling')
        return self._close(before, condition, side)


def recipe(preview, cells, values=None, fields=None, regions=(), ratios=None, edges=None):
    axes = [a['id'] for a in preview['axes']]
    cells = [cells] * len(axes) if isinstance(cells, int) else cells
    mesh = {a: {'cells': n, 'ratio': (ratios or {}).get(a, '1')} for a, n in zip(axes, cells)}
    mesh.update({a: {'edges': row, 'unit': 'm'} for a, row in (edges or {}).items()})
    return {'format': 'rage.spatial-execution', 'version': 1, 'sourceSignature': preview['sourceSignature'], 'mesh': mesh,
            'regions': [{'id': i, 'name': i, 'unit': 'cm', 'box': box} for i, box in regions],
            'values': {n: {'text': repr(v) if not isinstance(v, str) else v, 'unit': u} for n, (v, u) in (values or {}).items()},
            'fields': {n: {'unit': u, 'background': b, 'regions': r} for n, (b, r, u) in (fields or {}).items()}}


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
            'preview': empty, 'meshPreview': prepare(request), 'recipe': chosen, 'result': resolve(request)}


if __name__ == '__main__':
    SAMPLE.write_text(json.dumps(interface_sample(), ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf8', newline='\n')
