"""Thermally coupled equilibrium regions with any number of reactions, closed or with streams (F5, 28 December 2026).

Internal acceptance authors; never imported by the product library. The Model is built by the physical
journals and the recorded shared operations only. Declared: the laws, the definitions of masses, conserved
coordinates and extents, the source densities, the stream laws and the chemical potentials. Results of
operations: the balances of the conserved coordinates (the rates cancel), the amounts and the equilibrium
conditions, either from the entropy balance (route='second_law') or from a virtual variation with a declared
stationarity premise (route='virtual').
"""
import copy

import sympy as sp

import equilibrium_reaction_liquid_inputs as L
from derived_closure_inputs import _datum
from second_law_inputs import Deduction, f, local, T as TIME
from core.compilador.derived_graph import source_signature
from core.modelo import leer_modelo_comun

OWNER = 'region'


def source(case):
    """The physical journals of the region and, in an open region, one inlet and one outlet.

    `moreStreams` adds streams {id, law(q, i), enthalpy(q) or None, feed: {T, P, z} or None, data: {name: (value, unit)}}."""
    count = len(case['species'])
    model = L.thermal_source(OWNER, case['species'], case['package'], case['phase'], case['anchor'], case.get('pressure', 1e5),
                             rigid='volume' in case, rigid_volume=case.get('volume', 1.), streams=bool(case.get('feed')))
    model['id'] = 'coupled-equilibrium-region'
    feed = case.get('feed')
    if feed:
        _datum(model, 'feed.T', feed['T'], 'K', 'frontera')
        _datum(model, 'feed.P', feed['P'], 'Pa', 'frontera')
        for name in ('feed', 'product'):
            stream = {'id': name, 'desde': None if name == 'feed' else OWNER, 'hasta': OWNER if name == 'feed' else None,
                      'componenteIds': list(range(1, count + 1)), 'mecanismo': 'convectivo', 'constante': False,
                      'materia': {'modo': 'por_componente', 'base': 'masica', 'caudalIds': {}}}
            if name == 'feed':
                stream['estadoExterior'] = {'temperaturaId': 'feed.T', 'presion': {'tipo': 'dato', 'datoId': 'feed.P'},
                                            'composicion': {'base': 'molar', 'fracciones': {str(i): z for i, z in enumerate(feed['z'], 1)}}}
            model['corrientes'].append(stream)
        for more in case.get('moreStreams', []):
            stream = copy.deepcopy(model['corrientes'][0 if more.get('feed') else 1])
            stream['id'] = more['id']
            if more.get('feed'):
                _datum(model, more['id'] + '.T', more['feed']['T'], 'K', 'frontera')
                _datum(model, more['id'] + '.P', more['feed']['P'], 'Pa', 'frontera')
                stream['estadoExterior'].update(temperaturaId=more['id'] + '.T', presion={'tipo': 'dato', 'datoId': more['id'] + '.P'})
                stream['estadoExterior']['composicion']['fracciones'] = {str(i): z for i, z in enumerate(more['feed']['z'], 1)}
            model['corrientes'].append(stream)
    return leer_modelo_comun(model)


def _balances(d, case, rates):
    """dn_i/dt = F_i + sum_r nu_ir r_r, with the package molar masses and the recorded stream laws."""
    a, q, rows, flows = d.author, d.q, [], {}
    V = f('V__' + OWNER)
    for more in case.get('moreStreams', []):
        for name, (_, unit) in more.get('data', {}).items():
            d.add('declare_symbol', name=name, unit=unit)
    for i in range(1, len(case['species']) + 1):
        M, mass, n = sp.Symbol(f'molar_mass_{i}__{OWNER}', real=True), f(f'm__{OWNER}__{i}'), f(f'n_{i}__{OWNER}')
        relation = a.relation(q(mass), q(M) + '*' + q(n), 'Mass from the amount and the package molar mass', kind='definition')
        current = next(k for k in a.selected if k.startswith('matter.' + OWNER + '.') and a.source.nodes[k].equation.lhs == sp.diff(mass, TIME))
        volume = next((v for v in a.source.nodes[current].equation.free_symbols if str(v) == 'V__' + OWNER), V)
        current = a.substitute(current, relation, mass)
        for stem, sign in (('g', 1), ('c', -1)):
            density = f(f'{stem}__{OWNER}__{i}')
            terms = '+'.join(f'{max(sign * row[i - 1], 0)}*{q(M)}*{q(f(rate))}/{q(volume)}' for row, rate in zip(case['nu'], rates))
            definition = a.relation(q(density), terms, 'Uniform stoichiometric source density', kind='definition')
            current = a.substitute(current, definition, density)
        if case.get('feed'):
            fraction = q(f(f'phase_x_{i}__{OWNER}__' + ('L' if case['phase'] == 'liquid' else 'V')))
            for stream, right, reason in [('feed', 'feedRate*' + q(f(f'inlet_mass_fraction_{i}__feed')), 'Prescribed feed rate with the declared inlet composition'),
                                          ('product', f'productRate*{fraction}*{q(M)}', 'The outlet draws the uniform contents of the region'),
                                          *((more['id'], more['law'](q, i), 'Law of one more stream') for more in case.get('moreStreams', []))]:
                flow = f(f'q__{stream}__{i}')
                flows[stream, i] = a.relation(q(flow), right, reason, kind='constitutive')
                current = a.substitute(current, flows[stream, i], flow)
        rows.append(d.add('divide', sources=[current], right=q(M)))
    return rows, flows


def _energy(d, case, flows):
    """The recorded enthalpy (or rigid internal-energy) balance with its stream enthalpies and heat rate."""
    a, q = d.author, d.q
    energy = f(('U__' if 'volume' in case else 'H__') + OWNER)
    current = d.row('energy.' + OWNER + '.', sp.diff(energy, TIME))
    if case.get('feed'):
        for (stream, i), relation in flows.items():
            current = a.substitute(current, relation, f(f'q__{stream}__{i}'), 'energy')
        label = 'L' if case['phase'] == 'liquid' else 'V'
        for stream, right in [('feed', q(f('inlet_specific_enthalpy__feed'))),
                              ('product', q(f(f'phase_h__{OWNER}__{label}')) + '/' + q(f(f'phase_M__{OWNER}__{label}'))),
                              *((more['id'], more['enthalpy'](q)) for more in case.get('moreStreams', []) if more.get('enthalpy'))]:
            average = f('energy_average_0__' + stream)
            relation = a.relation(q(average), right, 'Stream specific enthalpy of the package, with the formation reference of the region', 'energy', 'constitutive')
            current = a.substitute(current, relation, average, 'energy')
    heat = f('energy_heat_rate__' + OWNER)
    if case.get('heat'):
        d.add('declare_symbol', name='heaterPower', unit='W')
    relation = a.relation(q(heat), 'heaterPower' if case.get('heat') else '0', 'Constant heater power' if case.get('heat') else 'Adiabatic boundary', 'energy')
    return energy, a.substitute(current, relation, heat, 'energy'), relation


def _potentials(d, case, amounts):
    """One constitutive chemical potential per reacting species, in the form that the package phase executes."""
    a, q = d.author, d.q
    T, P = f('T__' + OWNER), f('P__' + OWNER)
    total = '(' + '+'.join(q(n) for n in amounts) + ')'
    relations = {}
    for i, n in enumerate(amounts, 1):
        if not any(row[i - 1] for row in case['nu']):
            continue
        d.add('declare_function', name=f'standardPotential{i}', unit='J/mol', dependencies=[q(TIME)])
        if case['phase'] == 'liquid':
            d.add('declare_function', name=f'activityCoefficient{i}', unit='1', dependencies=[q(TIME)])
            argument = f'{q(n)}*activityCoefficient{i}/{total}'
        else:
            argument = f'{q(n)}*{q(P)}/({total}*standardPressure)'
        relations[i] = a.relation(q(f(f'mu_{i}__{OWNER}')), f'standardPotential{i}+gasConstant*{q(T)}*log({argument})',
                                  'Chemical potential of the declared package phase', family='thermodynamics', kind='constitutive')
    return relations


def _virtual_conditions(d, case, amounts):
    """dG = 0 at fixed T, P (or dS = 0 at fixed U, V) as a premise, along each stoichiometric displacement."""
    rows = []
    rigid = 'volume' in case
    for r, nu in enumerate(case['nu'], 1):
        d.add('declare_symbol', name=f'virtualExtent{r}', unit='mol')
        current = 'thermodynamics.' + OWNER + ('.fundamental' if rigid else '.dG')
        for name in ('UVS' if rigid else 'TPG'):
            current = d.thermo('state_variation', current, symbol=d.q(f(name + '__' + OWNER)), right='0', reason='Stationary state at interior chemical equilibrium')
        for n, coefficient in zip(amounts, nu):
            current = d.thermo('state_variation', current, symbol=d.q(n), right=f'{coefficient}*virtualExtent{r}', reason='Stoichiometric virtual displacement')
        d.thermo('declare_domain', current, symbol=f'virtualExtent{r}', domain='nonzero', reason='Nonzero virtual displacement')
        rows.append(d.thermo('divide', current, right=f'virtualExtent{r}*gasConstant*' + d.q(f('T__' + OWNER))))
    return rows


def _second_law_conditions(d, case, balances, energy_row, heat_relation, rates):
    """The coefficient of each two-sided rate in the entropy production, deduced from the local entropy balance."""
    q, out = d.q, {}
    for row in case['nu']:       # total mass is conserved by each reaction: a relation between the package molar masses
        sides = ['+'.join(f'{abs(v)}*' + q(sp.Symbol(f'molar_mass_{i}__{OWNER}', real=True)) for i, v in enumerate(row, 1) if v * sign > 0) for sign in (-1, 1)]
        d.author.relation(*sides, 'Mass conservation of the reaction', kind='constraint')
    out['law'], current = d.integrate_law(OWNER)
    current = d.heat(OWNER, d.uniform_temperature(OWNER, current), False)
    out['entropy'] = current = d.substitute(current, heat_relation, f('energy_heat_rate__' + OWNER))
    out['sign'] = d.production_sign(out['law'])
    out['gibbs'] = state = d.gibbs_rate(OWNER)
    if 'volume' in case:
        state = d.substitute(state, energy_row, sp.diff(f('U__' + OWNER), TIME))
        state = d.substitute(state, d.rigid_volume(OWNER), sp.diff(f('V__' + OWNER), TIME))
    else:
        first = d.row('energy.' + OWNER + '.', sp.diff(f('U__' + OWNER), TIME))
        state = d.substitute(state, first, sp.diff(f('U__' + OWNER), TIME))
        state = d.substitute(state, heat_relation, f('energy_heat_rate__' + OWNER))
    for i, row in enumerate(balances, 1):
        state = d.substitute(state, row, sp.diff(f(f'n_{i}__{OWNER}'), TIME))
    state = d.substitute(state, current, sp.diff(f('S__' + OWNER), TIME))
    out['production'] = d.thermo('isolate', state, symbol=q(f('entropy_production_rate__' + OWNER)))
    out['directions'] = [d.thermo('declare_domain', out['production'], symbol=q(f(rate)), domain='real', reason='Interior composition: the reaction can advance or reverse')
                         for rate in rates]
    out['conditions'] = [d.thermo('equilibrium_condition', out['production'], symbol=q(f(rate)), domains=[out['sign'], *out['directions']],
                                  reason='The region is at chemical equilibrium') for rate in rates]
    return [d.thermo('divide', c, right='gasConstant') for c in out['conditions']], out


def author(case):
    """Model -> Transform -> Solve. Returns (common model, recorded ids, the driver)."""
    d = Deduction(source(case))
    a, q, add = d.author, d.q, d.add
    species, nu = case['species'], case['nu']
    count, reactions = len(species), len(nu)
    product = case['extentSpecies']                                  # zero-based, one per reaction, zero reference amount
    others = [j for j in range(count) if j not in product]
    amounts = [f(f'n_{i}__{OWNER}') for i in range(1, count + 1)]
    b = [f(f'conserved{j}') for j in range(len(others))]
    xi = [f(f'extent{r}') for r in range(1, reactions + 1)]
    rates = [f'reactionRate{r}' for r in range(1, reactions + 1)]
    for name, unit in [*((str(x.func), 'mol') for x in [*b, *xi]), *((r, 'mol/s') for r in rates)]:
        add('declare_function', name=name, unit=unit, dependencies=[q(TIME)])
    for name, unit in [*((f'zeroReference{k + 1}', 'mol') for k in product), ('gasConstant', 'J/(mol*K)'), *([('standardPressure', 'Pa')] if case['phase'] != 'liquid' else []),
                       *([('feedRate', 'kg/s'), ('productRate', 'mol/s')] if case.get('feed') else [])]:
        add('declare_symbol', name=name, unit=unit)
    balances, flows = _balances(d, case, rates)
    energy, energy_row, heat_relation = _energy(d, case, flows)

    # Conserved coordinates: b_j = n_j + sum_k c_jk n_k with nu_j + c_j nu_K = 0, so that every rate cancels.
    K = sp.Matrix(reactions, reactions, lambda r, c: sp.Rational(nu[r][product[c]]))
    states, definitions, reconstructions = [], [], []
    for j, left in enumerate(others):
        c = -K.LUsolve(sp.Matrix([sp.Rational(row[left]) for row in nu]))
        terms = [(c[s], product[s]) for s in range(reactions) if c[s] != 0]
        relation = a.relation(q(b[j]), q(amounts[left]) + ''.join(f'+({value})*{q(amounts[k])}' for value, k in terms),
                              'Conserved coordinate of the stoichiometry', kind='definition')
        rows = [balances[k] if value == 1 else add('multiply', sources=[balances[k]], right=str(value)) for value, k in terms]
        combined = add('combine', sources=[balances[left], *rows]) if rows else balances[left]
        definitions.append(relation)
        rate = add('differentiate', sources=[relation], symbol=q(TIME))
        states.append({'quantityId': q(b[j]), 'equationId': a.substitute(rate, combined, sp.diff(amounts[left], TIME))})
    # Each rate follows from the balances of the extent species: r = K^-T (dn_K/dt - F_K). In a closed region it is dxi/dt.
    inverse = K.T.inv()
    for r, rate in enumerate(rates):
        rows = [balances[product[c]] if inverse[r, c] == 1 else add('multiply', sources=[balances[product[c]]], right=str(inverse[r, c]))
                for c in range(reactions) if inverse[r, c] != 0]
        combined = add('combine', sources=rows) if len(rows) > 1 else rows[0]
        reconstructions.append({'quantityId': q(f(rate)), 'equationId': add('isolate', sources=[combined], symbol=q(f(rate)))})
    extents = {}
    for s, k in enumerate(product):
        extents[k] = a.relation(q(amounts[k]), '+'.join(f'({nu[r][k]})*{q(xi[r])}' for r in range(reactions) if nu[r][k]),
                                'Extents of the species with zero reference amount', kind='definition')
        reconstructions.append({'quantityId': q(amounts[k]), 'equationId': extents[k]})
    for left, relation in zip(others, definitions):
        for k in product:
            if a.result.graph.nodes[relation].equation.has(amounts[k]):
                relation = a.substitute(relation, extents[k], amounts[k])
        reconstructions.append({'quantityId': q(amounts[left]), 'equationId': add('isolate', sources=[relation], symbol=q(amounts[left]))})
    states.append({'quantityId': q(energy), 'equationId': energy_row})
    T, P = f('T__' + OWNER), f('P__' + OWNER)
    d.thermo('declare_domain', 'thermodynamics.' + OWNER + '.package-enthalpy', symbol=q(T), domain='interval', lower=repr(float(case['temperatureBox'][0])),
             upper=repr(float(case['temperatureBox'][1])), lowerOpen=False, upperOpen=False, endpointUnit='K', reason='Validity interval of the closure temperature')
    potentials = _potentials(d, case, amounts)
    ids = {'balances': balances, 'potentials': potentials, 'energy': energy_row}
    if case.get('route', 'virtual') == 'second_law':
        conditions, law = _second_law_conditions(d, case, balances, energy_row, heat_relation, rates)
        ids.update(law)
    else:
        conditions = _virtual_conditions(d, case, amounts)
    for r, row in enumerate(nu):
        for i, relation in potentials.items():
            if row[i - 1]:
                conditions[r] = d.substitute(conditions[r], relation, f(f'mu_{i}__{OWNER}'))
    ids['rows'] = conditions
    model, _, _ = a.finish({})

    entry = {'provider': 'package', 'species': list(species), 'phaseId': 'liquido' if case['phase'] == 'liquid' else 'vapor',
             'standardState': 'pure_liquid_TP' if case['phase'] == 'liquid' else 'ideal_gas_P0', 'anchor': case['anchor'], 'packageId': 'reactionPackage',
             'temperatureId': q(T), 'pressureId': q(P), 'amountIds': [q(n) for n in amounts],
             'referenceIds': [q(b[others.index(i)]) if i in others else f'zeroReference{i + 1}' for i in range(count)], 'extentIds': [q(x) for x in xi],
             'reactions': [{'id': f'reaction{r}', 'stoichiometry': [str(v) for v in row], 'equationId': conditions[r - 1]} for r, row in enumerate(nu, 1)]}
    model['motores']['equilibriumReactions'] = {'format': 'rage.equilibrium-reactions', 'version': 1, 'volumes': {OWNER: entry}}

    def datum(key, value, unit):
        return _datum(model, key, value, unit)
    parameters = {**{f'zeroReference{k + 1}': datum(f'zero{k + 1}', 0, 'mol') for k in product}, 'gasConstant': datum('R', 8.314462618, 'J/(mol*K)')}
    if case['phase'] != 'liquid':
        parameters['standardPressure'] = datum('P0', 1e5, 'Pa')
    if 'volume' in case:
        parameters[q(f('V__' + OWNER))] = OWNER + '.rigidVolume'
        parameters[q(sp.Symbol('V__' + OWNER, positive=True))] = OWNER + '.rigidVolume'
    else:
        parameters[q(P)] = OWNER + '.pressure'
    if case.get('heat'):
        parameters['heaterPower'] = datum('heaterPower', case['heat'], 'W')
    if case.get('feed'):
        parameters.update(feedRate=datum('feedRate', case['feed']['rate'], 'kg/s'), productRate=datum('productRate', case['feed']['product'], 'mol/s'))
        parameters.update({name: datum(name, *value) for more in case.get('moreStreams', []) for name, value in more.get('data', {}).items()})
    boxes = case.get('conservedBoxes') or [[case['n0'][j] - 1e-3, case['n0'][j] + 1e-3] for j in others]
    initial = {q(x): datum(f'initial{j}', case['n0'][left], 'mol') for j, (x, left) in enumerate(zip(b, others))}
    bounds = {q(x): {'lowerDataId': datum(f'b{j}lower', box[0], 'mol'), 'upperDataId': datum(f'b{j}upper', box[1], 'mol')} for j, (x, box) in enumerate(zip(b, boxes))}
    initial[q(energy)] = datum('initialEnergy', case['energy'], 'J')
    box = case.get('energyBox') or [case['energy'] - 1, case['energy'] + 1]
    bounds[q(energy)] = {'lowerDataId': datum('energylower', box[0], 'J'), 'upperDataId': datum('energyupper', box[1], 'J')}
    variables = {q(x): {'seedDataId': datum(f'extent{r}seed', seed, 'mol'), 'lowerDataId': datum(f'extent{r}lower', low, 'mol'),
                        'upperDataId': datum(f'extent{r}upper', high, 'mol'), 'scaleDataId': datum(f'extent{r}scale', 1, 'mol')}
                 for r, (x, (low, high), seed) in enumerate(zip(xi, case['extentBoxes'], case['seeds']), 1)}
    model['estudio'] = {'tipo': 'temporal', 'tiempoId': datum('tf', case.get('horizon', 1), 's'), 'muestras': case.get('samples', 3), 'metodoSolicitado': 'bdf',
                        'rtol': case.get('rtol', 1e-9), 'atol': {'cantidad': 1e-10, 'energia': 1e-4 if case.get('feed') else 1e-6}}
    model['motores']['derivedExecution'] = {
        'format': 'rage.derived-execution', 'version': 4, 'sourceSignature': source_signature(model), 'timeId': q(TIME), 'states': states,
        'algebraic': [{'quantityId': q(x), 'equationId': row} for x, row in zip(xi, conditions)], 'reconstructions': reconstructions,
        'parameters': parameters, 'initialValues': initial, 'initialEquations': [], 'checks': [],
        'nonlinear': {'variables': variables, 'residualScales': {row: datum('affinityScale', 1, '1') for row in conditions},
                      'residualTolerance': 1e-11, 'stepTolerance': 1e-12, 'maxIterations': 30, 'maxBacktracks': 20},
        'dae': {'stateBounds': bounds, 'driftTolerance': 1e-9}}
    return leer_modelo_comun(copy.deepcopy(model)), ids, d


# --- independent references (mpmath; thermo UNIFAC for the liquid activity) ----------------------------------
def equilibrium_reference(case, energy=None, start=None):
    """(extents, T, P) that satisfy sum_i nu_ri mu_i = 0 for every reaction and the energy at given P (or V).

    Newton in all extents and T at once, 50 digits for a gas. It shares no code with the Engine: the potentials and
    energies are those of `equilibrium_reaction_liquid_inputs`. The UNIFAC terms are binary64 (about 1e-12 relative)."""
    mp = L.mp
    mp.mp.dps = 50
    species, nu, reactions = case['species'], case['nu'], len(case['nu'])
    n0, E0 = [mp.mpf(v) for v in case['n0']], mp.mpf(case['energy'] if energy is None else energy)
    liquid, rigid = case['phase'] == 'liquid', 'volume' in case

    def state(z):
        n = [n0[i] + mp.fsum(nu[r][i] * z[r] for r in range(reactions)) for i in range(len(species))]
        T, N = z[-1], mp.fsum(n)
        return n, T, N, N * L.R * T / mp.mpf(case['volume']) if rigid else mp.mpf(repr(float(case['pressure'])))

    def residual(*z):
        n, T, N, P = state(z)
        if liquid:
            gamma = L.ln_gamma(species, [float(v / N) for v in n], float(T), 'original')
            potential = [L.pure_liquid_potential(c, T, P) / (L.R * T) + mp.log(v / N) + mp.mpf(float(g)) for c, v, g in zip(species, n, gamma)]
            energy_error = L.liquid_enthalpy(species, n, T, P, 'original') - E0
        else:
            potential = [L.gas_potential(c, T, P, v / N) / (L.R * T) for c, v in zip(species, n)]
            energy_error = mp.fsum(v * (L.gas_enthalpy_molar(c, T) - (L.R * T if rigid else 0)) for c, v in zip(species, n)) - E0
        return [mp.fsum(v * m for v, m in zip(row, potential) if v) for row in nu] + [energy_error / 100000]
    guess = start or [*case['seeds'], sum(case['temperatureBox']) / 2]
    if liquid:      # the binary64 activity terms need finite differences well above 1e-16
        z = [mp.mpf(v) for v in guess]
        for _ in range(30):
            here, columns = residual(*z), []
            for k, step in enumerate([mp.mpf('1e-4')] * reactions + [mp.mpf('1e-2')]):
                ends = [residual(*(v + (s * step if m == k else 0) for m, v in enumerate(z))) for s in (1, -1)]
                columns.append([(a - b) / (2 * step) for a, b in zip(*ends)])
            change = mp.lu_solve(mp.matrix(columns).T, -mp.matrix(here))
            z = [v + change[k] for k, v in enumerate(z)]
            if max(abs(change[k]) for k in range(len(z))) < mp.mpf('1e-13'):
                break
        assert max(map(abs, residual(*z))) < mp.mpf('1e-12')
    else:
        root = mp.findroot(residual, tuple(map(mp.mpf, guess)), tol=mp.mpf('1e-60'), maxsteps=60)
        z = [root[i] for i in range(reactions + 1)]
    n, T, _, P = state(z)
    return z[:-1], T, P, n


def open_reference(case, rtol=1e-11):
    """Contents, T, P and extents at the horizon of an open region, integrated without the Engine.

    States: the reaction invariants b_j = n_j + sum_k c_jk n_k and the energy (H, or U of a rigid region). The feed
    enters at its own enthalpy, the outlet draws the uniform contents: dn/dt = F z - W x + nu^T r, and the rates r drop out
    of db/dt. The composition at every evaluation is `equilibrium_reference` in binary64 Newton form."""
    import numpy as np
    from scipy.integrate import solve_ivp
    species, nu, feed, R = case['species'], np.array(case['nu'], float), case['feed'], float(L.R)
    rigid, product = 'volume' in case, case['extentSpecies']
    others = [j for j in range(len(species)) if j not in product]
    masses = np.array([L.data.especie(c).M for c in species], float)
    z = np.array(feed['z'], float)
    F = feed['rate'] / (z @ masses)                           # mol/s
    h_feed = float(sum(x * L.gas_enthalpy_molar(c, L.mp.mpf(feed['T'])) for x, c in zip(z, species) if x))
    C = -nu[:, others].T @ np.linalg.inv(nu[:, product]).T     # b = n_others + C n_product
    a = np.array([[float(v) for v in L._poling(c)] for c in species])
    H0 = np.array([float(L.rx.Hfg(c)) for c in species])
    S0 = np.array([float(L.rx.S0g(c)) for c in species])
    T0, P0, powers = float(L.T0), float(L.P0), np.arange(a.shape[1])

    def molar(T):
        h = H0 + R * (a * (T**(powers + 1) - T0**(powers + 1)) / (powers + 1)).sum(axis=1)
        s = S0 + R * (a[:, 0] * np.log(T / T0) + (a[:, 1:] * (T**powers[1:] - T0**powers[1:]) / powers[1:]).sum(axis=1))
        return h, s, R * (a * T**powers).sum(axis=1)

    def closure(y, guess):
        base = np.zeros(len(species))
        base[others] = y[:-1]
        x = np.array(guess, float)
        for _ in range(60):
            n = base + nu.T @ x[:-1]
            T, N = x[-1], n.sum()
            h, s, cp = molar(T)
            P = N * R * T / case['volume'] if rigid else case['pressure']
            g = nu @ ((h - T * s) / (R * T) + np.log(n / N * P / P0))
            e, slope, de = (h - R * T, n @ (cp - R), nu @ (h - R * T)) if rigid else (h, n @ cp, nu @ h)
            J = np.zeros((len(nu) + 1,) * 2)
            J[:-1, :-1] = (nu / n) @ nu.T - (0 if rigid else np.outer(nu.sum(axis=1), nu.sum(axis=1)) / N)
            J[:-1, -1] = -de / (R * T**2)
            J[-1, :-1], J[-1, -1] = de, slope
            step = np.linalg.solve(J, -np.append(g, n @ e - y[-1]))
            x += step
            if np.max(np.abs(step / np.append(np.ones(len(nu)), 300))) < 1e-14:
                break
        n = base + nu.T @ x[:-1]
        return x, n, n.sum() * R * x[-1] / case['volume'] if rigid else case['pressure']
    last = [np.array([*case['seeds'], sum(case['temperatureBox']) / 2])]

    def rhs(_, y):
        last[0], n, _ = closure(y, last[0])
        out = F * z - feed['product'] * n / n.sum()
        return np.append(out[others] + C @ out[product], F * h_feed - feed['product'] * (n @ molar(last[0][-1])[0]) / n.sum() + case.get('heat', 0))
    y0 = np.append(np.array(case['n0'], float)[others], case['energy'])
    solution = solve_ivp(rhs, (0, case['horizon']), y0, method='DOP853', rtol=rtol, atol=np.append(np.full(len(others), 1e-12), 1e-6))
    x, n, P = closure(solution.y[:, -1], last[0])
    return {'n': n, 'T': x[-1], 'P': P, 'extents': x[:-1], 'states': solution.y[:, -1], 'initial': y0, 'F': F * z, 'feedEnthalpy': h_feed, 'trajectory': solution, 'closure': closure}


# --- cases shared by the F5 execution tests -----------------------------------------------------------------
SPECIES = [*L.RIGID, '64-17-5', '71-43-2']                         # water, toluene, methanol, acetone, ethanol, benzene
NU = [[*L.RIGID_NU, 0, 0], [0, -1, -1, 0, 1, 1]]                   # both element balanced; they share toluene and methanol
N0 = (1, 8, 4, 0, 0, 1)
LIQUID = ['64-19-7', '64-17-5', '141-78-6', '7732-18-5', '67-56-1', '108-88-3', '71-43-2']
LIQUID_NU = [[-1, -1, 1, 1, 0, 0, 0], [0, 1, 0, 0, -1, -1, 1]]     # esterification; methanol + toluene = ethanol + benzene
LIQUID_N0 = (4, 3, 0, 1, 3, 2, 0)


def vapour(reactions=2, rigid=True, **options):
    """Closed ideal-gas package vapour that enters at 370 K, with one or two reactions."""
    species, nu, n0 = (SPECIES, NU, N0) if reactions == 2 else (L.RIGID, [L.RIGID_NU], L.RIGID_REFERENCE)
    energy = float((L.gas_internal_energy if rigid else L.gas_enthalpy)(species, n0, 370.))
    return {'species': species, 'nu': nu, 'extentSpecies': [3, 4][:reactions], 'n0': n0, 'package': 'unifac-original', 'phase': 'vapor', 'anchor': 'gas',
            'energy': energy, 'temperatureBox': (380, 420), 'seeds': [.7, 1.4][:reactions], 'horizon': .1, 'samples': 2, 'rtol': 1e-7,
            **({'volume': 4.} if rigid else {'pressure': 1e4}), **options}


def liquid(**options):
    """Closed UNIFAC liquid that enters at 340 K and 1 atm, with two reactions."""
    return {'species': LIQUID, 'nu': LIQUID_NU, 'extentSpecies': [2, 6], 'n0': LIQUID_N0, 'package': 'unifac-original', 'phase': 'liquid', 'anchor': 'liquid',
            'pressure': 101325., 'temperatureBox': (340, 350), 'seeds': [2.1, .8], 'horizon': .1, 'samples': 2, 'rtol': 1e-6,
            'energy': float(L.liquid_enthalpy(LIQUID, LIQUID_N0, 340., 101325., 'original')), **options}


def with_boxes(case, extents, width=.05):
    """The declared extent boxes around known extents; the seed is not the solution."""
    return {**case, 'extentBoxes': [(float(x) - width, float(x) + width) for x in extents], 'seeds': [float(x) - .7 * width for x in extents]}


def feed_of(case, z, T, moles, product):
    """One feed of `moles` mol/s and an outlet of `product` mol/s."""
    mass = sum(x * L.data.especie(c).M for x, c in zip(z, case['species']))
    return {'T': T, 'P': case.get('pressure', 1e4), 'z': list(z), 'rate': moles * mass, 'product': product}


def with_trajectory_boxes(case, reference, width=.03):
    """Declared boxes that contain the independent trajectory, with margins."""
    import numpy as np
    states = reference['trajectory'].y
    points = np.array([reference['closure'](y, [*case['seeds'], sum(case['temperatureBox']) / 2])[0] for y in states.T])
    low, high = states.min(axis=1), states.max(axis=1)
    margin = .05 * (high - low) + 1e-3
    return {**case, 'extentBoxes': [(float(a) - width, float(b) + width) for a, b in zip(points[:, :-1].min(axis=0), points[:, :-1].max(axis=0))],
            'seeds': [float(x) for x in points[0][:-1]],
            'temperatureBox': (float(points[:, -1].min()) - 3, float(points[:, -1].max()) + 3),
            'conservedBoxes': [(float(a), float(b)) for a, b in zip((low - margin)[:-1], (high + margin)[:-1])],
            'energyBox': (float(low[-1] - .01 * abs(low[-1])), float(high[-1] + .01 * abs(high[-1])))}


def run(case):
    """(series by name, system, model, ids, driver) of the executed case."""
    from core.compilador.derived import DerivedSystem, resolve_system
    model, ids, d = author(case)
    system = DerivedSystem(copy.deepcopy(model))
    result = resolve_system(system)
    assert result['estado'] == 'resuelto', result.get('mensaje')
    return {s['nombre']: s['valores'] for s in result['series']}, system, model, ids, d


def element_amounts(species, n):
    """Moles of each element in the amounts n (independent of the Engine's formula parser)."""
    from thermo.chemical import search_chemical
    from chemicals.elements import nested_formula_parser
    formulas = [nested_formula_parser(search_chemical(c).formula) for c in species]
    return {e: sum(float(v) * formula.get(e, 0) for v, formula in zip(n, formulas)) for e in sorted(set().union(*formulas))}
