"""Second-law deductions authored with the shared Model operations (F5, 27 December 2026).

Internal acceptance authors; never imported by the product library. Only laws,
definitions, closures and premises are declared. The rate form of the entropy
production and the equilibrium conditions are results of the recorded operations.
"""
import sympy as sp

from m1_acceptance import SharedAuthor, thermal_source
from core.balances import energy_derivation as energy, material_derivation as material
from core.mathematics.contract import read_definition
from core.mathematics.provenance import source_signatures
from core.mathematics.session import replay_operations
from core.modelo import leer_modelo_comun
from core.modelo.equation_workbench import _known_unit
from core.modelo.operation_journal import replay

T = sp.Symbol('t', real=True)
XYZ = sp.symbols('x y z', real=True)
FIRST_LAW = ('start', 'pressure_stress', 'no_kinetic', 'no_viscous_work', 'no_body_work', 'no_volume_source',
             'integrate', 'reynolds', 'total', 'uniform_state', 'uniform_pressure')


def f(name):
    return sp.Function(name)(T)


def local(name):
    return sp.Function(name)(*XYZ, T)


def region_source(owners=('region',), count=4, rigid=True, adiabatic=True, reacting=True, omit=(), feed=False):
    """Closed regions whose component and energy balances come from the physical journals.

    `omit` leaves out first-law assumptions and `feed` adds a material stream;
    both serve the tests of refused regions."""
    model = thermal_source(owners)
    model.update(id='second-law', nombre='Second-law deduction (test)')
    model['componentes'] = [{'id': i, 'nombre': 'Component ' + str(i), 'simbolo': 'C' + str(i)} for i in range(1, count + 1)]
    matter = {'format': 'rage.material-derivation', 'version': 1, 'volumes': {}}
    first = {'format': 'rage.energy-derivation', 'version': 1, 'volumes': {}}
    for volume in model['volumenes']:
        owner = volume['id']
        volume['componenteIds'] = list(range(1, count + 1))
        volume['inicial']['cantidades']['datoIds'] = {str(i): owner + '.mass' for i in range(1, count + 1)}
        for action in ('start', *(() if reacting else ('no_reaction',)), *(('fixed_boundary',) if rigid else ()), 'integrate', 'total',
                       'impermeable_remainder', *(('uniform_generation', 'uniform_consumption') if reacting else ())):
            matter = material.edit_journal(matter, owner, {'kind': action})
        for action in (*(a for a in FIRST_LAW if a not in omit), *(('adiabatic',) if adiabatic else ()), *(() if rigid else ('prescribed_pressure',))):
            first = energy.edit_journal(first, owner, {'kind': action})
        volume['supuestos']['materia'] = material.replay_volume(matter['volumes'][owner])[-1]
        volume['supuestos']['energia'].update(replay(first['volumes'][owner], energy.fundamental, energy.normalize)[-1])
        if not rigid:
            model['datos'][owner + '.pressure'] = {'magnitud': 'pressure', 'funcion': 'frontera',
                'declaracion': {'texto': '100000', 'unidad': 'Pa'}, 'origen': {'propietarioId': 'volumen:' + owner, 'ruta': 'pressure'}}
            del model['datos'][owner + '.volume']
            volume['frontera'] = {'tipo': 'presion_prescrita', 'presionId': owner + '.pressure'}
    if feed:
        model['corrientes'] = [{'id': 'feed', 'desde': None, 'hasta': owners[0], 'componenteIds': list(range(1, count + 1)), 'mecanismo': 'convectivo',
                                'constante': False, 'materia': {'modo': 'por_componente', 'base': 'masica', 'caudalIds': {}}}]
    model['motores'].update(materialDerivation=matter, energyDerivation=first)
    return leer_modelo_comun(model)


class PinnedAuthor(SharedAuthor):
    """The shared driver with one replay per recorded step instead of three.

    The signatures come from the current replay, as `edit_history` computes
    them. The tests replay each finished history through the product path."""

    def append(self, kind, family='matter', **fields):
        operation = {'kind': kind, 'family': family, **fields}
        read_definition({'format': self.definition['format'], 'version': 1, 'operations': [operation], 'cursor': 1})
        signatures = source_signatures(self.result.graph, operation, self.result.units, _known_unit)
        if signatures:
            operation['sourceSignatures'] = signatures
        definition = {**self.definition, 'operations': [*self.definition['operations'], operation], 'cursor': self.definition['cursor'] + 1}
        self.result = replay_operations(self.source, self.selected, self.locations, self.units, definition,
                                        require_same_family=True, unit_resolver=_known_unit)
        self.definition = definition
        return 'operation.' + str(definition['cursor'])


class Deduction:
    """The recorded steps shared by every case; each method returns equation ids."""

    def __init__(self, model):
        self.author = PinnedAuthor(model)
        self.add, self.q = self.author.append, self.author.quantity

    def thermo(self, kind, *sources, **fields):
        return self.add(kind, family='thermodynamics', sources=list(sources), **fields)

    def equation(self, key):
        return self.author.result.graph.nodes[key].equation

    def row(self, prefix, lhs):
        """The last derived row of a physical journal with this left side."""
        return [k for k, n in self.author.source.nodes.items() if k.startswith(prefix) and isinstance(n.equation, sp.Equality) and n.equation.lhs == lhs][-1]

    def declare_law(self, owner):
        return self.thermo('declare_entropy_balance', 'thermodynamics.' + owner + '.fundamental', relation='energy.' + owner + '.local',
                           symbol=self.q(f('S__' + owner)), reason='Second law of thermodynamics')

    def integrate_law(self, owner):
        """Local law, integral, Gauss, Reynolds, inventories and a closed boundary: dS/dt = -flux(j_s) + Sigma."""
        law = self.declare_law(owner)
        current = self.thermo('reynolds', self.thermo('gauss', self.thermo('volume_integrate', law)))
        for definition in ('.inventory', '.production'):
            current = self.thermo('substitute_integral', current, relation=law + definition)
        current = self.thermo('close_boundary', current, symbol=self.q(local('velocity_energy__' + owner)), reason='Closed region: impermeable boundary')
        current = self.thermo('isolate', current, symbol=self.q(sp.diff(f('S__' + owner), T)))
        current = self.thermo('substitute', current, relation=law + '.flux', symbol=self.q(local('entropy_flux__' + owner)))
        for j in sorted((a for a in self.equation(current).atoms(sp.core.function.AppliedUndef) if a.func.__name__.startswith('j__' + owner)), key=str):
            current = self.thermo('close_boundary', current, symbol=self.q(j), reason='Closed region: no component diffuses across the boundary')
        return law, current

    def uniform_temperature(self, owner, current):
        current = self.thermo('change_dependencies', current, symbol=self.q(local('T__' + owner)), dependencies=[self.q(T)],
                              reason='Uniform temperature up to the boundary')
        return self.thermo('factor_uniform', current)

    def heat(self, owner, current, adiabatic):
        """Reuse the boundary condition or the heat rate already recorded by the first law."""
        row = 'energy.' + owner + ('.adiabatic-boundary' if adiabatic else '.rate-heat')
        return self.thermo('substitute_integral', current, relation=row)

    def production_sign(self, law):
        return self.thermo('integrate_inequality', law + '.production', domains=[law + '.second-law'])

    def gibbs_rate(self, owner):
        return self.thermo('process_rate', 'thermodynamics.' + owner + '.fundamental', symbol=self.q(T),
                           reason='The mixture stays in thermal and mechanical internal equilibrium while it reacts')

    def rigid_volume(self, owner):
        """dV/dt = 0 from the volume transport identity and the fixed boundary, both recorded by the first law."""
        vb = local('boundary_velocity_energy__' + owner)
        return self.add('substitute', family='energy', sources=['energy.' + owner + '.volume-transport'],
                        relation='energy.' + owner + '.fixed-boundary', symbol=self.q(vb))

    def substitute(self, current, relation, quantity):
        return self.thermo('substitute', current, relation=relation, symbol=self.q(quantity))

    def component_rates(self, owner, stoichiometry, rates):
        """dn_i/dt = sum_r nu_ir r_r from the component mass balances. stoichiometry: one row per rate."""
        q, add, author = self.q, self.add, self.author
        rows = []
        for i in range(1, len(stoichiometry[0]) + 1):
            add('declare_symbol', name=f'molarMass{i}', unit='kg/mol')
            M, mass, n = sp.Symbol(f'molarMass{i}', real=True), f(f'm__{owner}__{i}'), f(f'n_{i}__{owner}')
            relation = author.relation(q(mass), q(M) + '*' + q(n), 'Mass from molar amount and constant molar mass', kind='definition')
            current = next(k for k in author.selected if k.startswith('matter.' + owner + '.') and author.source.nodes[k].equation.lhs == sp.diff(mass, T))
            balance = author.source.nodes[current].equation
            V = next((v for v in balance.free_symbols if str(v) == 'V__' + owner), f('V__' + owner))  # constant in a rigid region
            current = author.substitute(current, relation, mass)
            for stem, sign in (('g', 1), ('c', -1)):
                source = f(f'{stem}__{owner}__{i}')
                terms = '+'.join(f'{max(sign * row[i - 1], 0)}*{q(M)}*{q(f(rate))}/{q(V)}' for row, rate in zip(stoichiometry, rates))
                definition = author.relation(q(source), terms, 'Uniform stoichiometric source density', kind='definition')
                current = author.substitute(current, definition, source)
            rows.append(add('divide', sources=[current], right=q(M)))
        self.conserve_mass(stoichiometry)
        return rows

    def conserve_mass(self, stoichiometry):
        """sum_i M_i nu_i = 0 for each rate: relations between the constant molar masses."""
        for row in stoichiometry:
            sides = ['+'.join(f'{abs(nu)}*molarMass{i}' for i, nu in enumerate(row, 1) if nu * sign > 0) for sign in (-1, 1)]
            if all(sides):
                self.author.relation(*sides, 'Mass conservation of the reaction', kind='constraint')


def reacting_region(rigid=True, adiabatic=True, stoichiometry=((-1, -1, 1, 1),), directions=('real',), owner='region'):
    """Entropy production and equilibrium conditions of one closed, uniform, reacting region."""
    d = Deduction(region_source((owner,), len(stoichiometry[0]), rigid, adiabatic))
    q = d.q
    rates = ['reactionRate' + (str(r + 1) if len(stoichiometry) > 1 else '') for r in range(len(stoichiometry))]
    for rate in rates:
        d.add('declare_function', name=rate, unit='mol/s', dependencies=[q(T)])
    out = {'components': d.component_rates(owner, stoichiometry, rates)}
    out['law'], current = d.integrate_law(owner)
    out['closed'] = current
    out['entropy'] = current = d.heat(owner, d.uniform_temperature(owner, current), adiabatic)
    out['sign'] = d.production_sign(out['law'])
    out['gibbs'] = state = d.gibbs_rate(owner)
    state = d.substitute(state, d.row('energy.' + owner + '.', sp.diff(f('U__' + owner), T)), sp.diff(f('U__' + owner), T))
    if rigid:
        out['volume'] = d.rigid_volume(owner)
        state = d.substitute(state, out['volume'], sp.diff(f('V__' + owner), T))
    for i, row in enumerate(out['components'], 1):
        state = d.substitute(state, row, sp.diff(f(f'n_{i}__{owner}'), T))
    state = d.substitute(state, current, sp.diff(f('S__' + owner), T))
    out['production'] = d.thermo('isolate', state, symbol=q(f('entropy_production_rate__' + owner)))
    out['inequality'] = d.thermo('apply_inequality', out['production'], domains=[out['sign']])
    out['directions'] = [d.thermo('declare_domain', out['production'], symbol=q(f(rate)), domain=domain, reason='Interior composition: the reaction can advance or reverse')
                         for rate, domain in zip(rates, directions)]
    out['rates'] = rates
    return d, out


def equilibrium(d, out, index=0, domains=None):
    """The condition for one reaction, normalized to sum nu_i mu_i = 0."""
    condition = d.thermo('equilibrium_condition', out['production'], symbol=d.q(f(out['rates'][index])),
                         domains=domains or [out['sign'], *out['directions']], reason='The region is at chemical equilibrium')
    return condition, d.thermo('multiply', condition, right='-1*' + d.q(f('T__region')))


def heat_through_wall(swapped=False, contacts_first=True):
    """Two uniform rigid regions exchange heat Q through a steady wall; the wall produces the entropy."""
    d = Deduction(region_source(('hot', 'cold', 'wall'), 1, True, False, reacting=False))
    q = d.q
    d.add('declare_function', family='energy', name='wallHeat', unit='W', dependencies=[q(T)])
    d.add('declare_function', family='energy', name='hotFace', unit='W', dependencies=[q(T)])
    d.add('declare_function', family='energy', name='coldFace', unit='W', dependencies=[q(T)])
    Q, hot_face, cold_face = f('wallHeat'), f('hotFace'), f('coldFace')
    out = {'law': {}, 'entropy': {}, 'production': {}, 'sign': {}}
    # Contact: the outward heat of the wall at each face enters the neighbouring region.
    contact = {} if not contacts_first else {'hot': d.author.relation(q(f('energy_heat_rate__hot')), 'hotFace', 'Shared face: heat leaving the wall enters the hot region', family='energy'),
               'cold': d.author.relation(q(f('energy_heat_rate__cold')), 'coldFace', 'Shared face: heat leaving the wall enters the cold region', family='energy')}
    out['contact'] = contact
    given = d.author.relation('hotFace', '-wallHeat', 'Define Q as the heat that the wall receives from the hot region', family='energy', kind='definition')
    for owner in ('hot', 'cold'):
        out['law'][owner], current = d.integrate_law(owner)
        out['entropy'][owner] = current = d.heat(owner, d.uniform_temperature(owner, current), False)
        state = d.gibbs_rate(owner)
        state = d.substitute(state, d.row('energy.' + owner + '.', sp.diff(f('U__' + owner), T)), sp.diff(f('U__' + owner), T))
        state = d.substitute(state, d.rigid_volume(owner), sp.diff(f('V__' + owner), T))
        amount = f(f'n_1__{owner}')
        d.add('declare_symbol', name='molarMass_' + owner, unit='kg/mol')
        M, mass = sp.Symbol('molarMass_' + owner, real=True), f(f'm__{owner}__1')
        relation = d.author.relation(q(mass), q(M) + '*' + q(amount), 'Mass from molar amount', kind='definition')
        balance = next(k for k in d.author.selected if k.startswith('matter.' + owner + '.') and d.author.source.nodes[k].equation.lhs == sp.diff(mass, T))
        balance = d.add('divide', sources=[d.author.substitute(balance, relation, mass)], right=q(M))
        state = d.substitute(state, balance, sp.diff(amount, T))
        state = d.substitute(state, current, sp.diff(f('S__' + owner), T))
        out['production'][owner] = d.thermo('isolate', state, symbol=q(f('entropy_production_rate__' + owner)))
    # Wall: two faces at the temperatures of the neighbours, no storage.
    out['law']['wall'], current = d.integrate_law('wall')
    out['wall_open'] = current
    temperatures = ('T__cold', 'T__hot') if swapped else ('T__hot', 'T__cold')
    surfaces = [{'rate': q(face), 'temperature': q(f(name))} for face, name in zip((hot_face, cold_face), temperatures)]
    flux = q(local('heat_flux_energy__wall'))
    reason = 'The wall touches only the two regions, at their temperatures'
    current = d.thermo('partition_boundary', current, symbol=flux, surfaces=surfaces, reason=reason)
    duty = d.add('partition_boundary', family='energy', sources=['energy.wall.rate-heat'], symbol=flux, surfaces=surfaces, reason=reason)
    first = d.row('energy.wall.', sp.diff(f('U__wall'), T))
    first = d.add('substitute', family='energy', sources=[first], relation=duty, symbol=q(f('energy_heat_rate__wall')))
    first = d.add('apply_zero', family='energy', sources=[first], symbol=q(sp.diff(f('U__wall'), T)), reason='Steady wall: no energy storage')
    first = d.add('substitute', family='energy', sources=[first], relation=given, symbol=q(hot_face))
    out['wall_energy'] = d.add('isolate', family='energy', sources=[first], symbol=q(cold_face))
    current = d.thermo('apply_zero', current, symbol=q(sp.diff(f('S__wall'), T)), reason='Steady wall: no entropy storage')
    current = d.substitute(current, given, hot_face)
    current = d.substitute(current, out['wall_energy'], cold_face)
    out['production']['wall'] = d.thermo('isolate', current, symbol=q(f('entropy_production_rate__wall')))
    out['sign']['wall'] = d.production_sign(out['law']['wall'])
    out['inequality'] = d.thermo('apply_inequality', out['production']['wall'], domains=[out['sign']['wall']])
    out['direction'] = d.thermo('declare_domain', out['production']['wall'], symbol=q(Q), domain='real', reason='Heat may pass through the wall in either direction')
    out['condition'] = d.thermo('equilibrium_condition', out['production']['wall'], symbol=q(Q), domains=[out['sign']['wall'], out['direction']],
                                reason='The two regions are in thermal equilibrium')
    return d, out
