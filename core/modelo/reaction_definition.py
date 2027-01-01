"""Strict kinetic declarations. No balance, caloric model or equilibrium solver."""
import re
import sympy as sp
from core.mathematics.contract import keys
from core.numeric_bounds import NumberBoundError, rational
from core.unidades import exact_conversion, ErrorUnidad

FORMAT = 'rage.kinetic-reactions'

# Version 3 rate factors. Each factor is a dimensionless function of one
# component concentration, so it never changes the unit of the rate constant.
# 'saturation': c/(K + c + c^2/Ki), the quasi-steady catalytic site balance with
# an optional substrate-inhibited complex (core.balances.saturation_rate_equations).
# 'product_inhibition': 1 - c/Cm, a declared empirical closure valid only for c < Cm.
FACTORS = {'saturation': (('componentId', 'halfSaturationDataId'), ('substrateInhibitionDataId',)),
           'product_inhibition': (('componentId', 'maximumDataId'), ())}
FACTOR_DATA = ('halfSaturationDataId', 'substrateInhibitionDataId', 'maximumDataId')


def coefficient(value):
    if not isinstance(value, str) or not re.fullmatch(r'-?\d{1,8}(?:/\d{1,8})?', value):
        raise ValueError('Stoichiometric coefficients must be exact rational strings.')
    try:result = sp.Rational(value)
    except (ValueError, ZeroDivisionError) as error:
        raise ValueError('A stoichiometric coefficient must have a nonzero denominator.') from error
    if not result.is_finite:
        raise ValueError('A stoichiometric coefficient must be finite.')
    return result


def datum(model, key, unit):
    if key not in model['datos']:
        raise ValueError('Missing kinetic datum: '+str(key))
    declaration = model['datos'][key]['declaracion']
    try:conversion = exact_conversion(declaration['unidad'])
    except ErrorUnidad as error:
        raise ValueError('Invalid kinetic datum unit: '+key) from error
    if conversion['afin'] or conversion['dimension'] != exact_conversion(unit)['dimension']:
        raise ValueError('Incompatible kinetic datum unit: '+key+'; expected '+unit)
    # Declarations are finite numerical constants, never executable text.
    text = declaration['texto']
    if not isinstance(text, str) or not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', text.strip()):
        raise ValueError('A kinetic datum must be a finite real constant: '+key)
    try:value = rational(text)
    except NumberBoundError as error:
        raise ValueError('Invalid kinetic datum '+str(key)+': '+str(error)+'.') from error
    return value * sp.Rational(conversion['factor'])


def read_definition(value, model):
    keys(value, ['format', 'version', 'volumes'])
    if value['format'] != FORMAT or type(value['version']) is not int or value['version'] not in (1, 2, 3):
        raise ValueError('Unsupported kinetic reaction format/version.')
    volumes = value['volumes']
    if not isinstance(volumes, dict) or len(volumes) > 160:
        raise ValueError('Kinetic volumes must be an object with at most 160 entries.')
    owners = {v['id']: v for v in model['volumenes']}
    for owner, entry in volumes.items():
        if owner not in owners:
            raise ValueError('Unknown kinetic volume: '+owner)
        volume = owners[owner]
        if not volume['balances']['materia']:
            raise ValueError('Kinetic reactions require active component balances.')
        keys(entry, ['volumeDataId' if value['version'] == 1 else 'volumeSource', 'molarMassDataIds', 'elements', 'reactions'])
        components = {str(c) for c in volume['componenteIds']}
        masses = entry['molarMassDataIds']
        if not isinstance(masses, dict) or set(masses) != components:
            raise ValueError('Declare a molar mass for every component of the kinetic volume.')
        if value['version'] == 1:
            if datum(model, entry['volumeDataId'], 'm3') <= 0:
                raise ValueError('The reacting volume must be positive.')
            if volume['frontera']['tipo'] == 'rigida' and datum(model, volume['frontera']['datoId'], 'm3') != datum(model, entry['volumeDataId'], 'm3'):
                raise ValueError('The reacting volume must match the declared rigid control volume.')
            if 'volumenDatoId' in volume and datum(model, volume['volumenDatoId'], 'm3') != datum(model, entry['volumeDataId'], 'm3'):
                raise ValueError('The reacting volume must match the declared material-volume datum.')
        else:
            keys(entry['volumeSource'], ['kind'])
            if entry['volumeSource']['kind'] != 'control_volume':
                raise ValueError('Version 2 uses the dynamic control-volume quantity V(t).')
        molar_masses = {c: datum(model, d, 'kg/mol') for c, d in masses.items()}
        if any(m <= 0 for m in molar_masses.values()):
            raise ValueError('Molar masses must be positive.')
        elements = entry['elements']
        if not isinstance(elements, dict) or not elements or len(elements) > 120:
            raise ValueError('Declare elemental composition (and charge where applicable).')
        for name, row in elements.items():
            if not isinstance(name, str) or not name.strip() or not isinstance(row, dict) or set(row) != components:
                raise ValueError('Each elemental/charge row must cover exactly the components.')
            if any(type(n) is not int or abs(n) > 100000 or name != 'charge' and n < 0 for n in row.values()):
                raise ValueError('Element counts must be nonnegative integers; charge may be signed.')
        reactions = entry['reactions']
        if not isinstance(reactions, list) or not 1 <= len(reactions) <= 100:
            raise ValueError('Declare between one and 100 kinetic reactions.')
        ids = set()
        for reaction in reactions:
            keys(reaction, ['id', 'stoichiometry', 'orders', 'rateConstantDataId'],
                 ['arrhenius'] + (['factors'] if value['version'] == 3 else []))
            rid = reaction['id']
            if not isinstance(rid, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,39}', rid) or rid in ids:
                raise ValueError('Reaction identities must be unique stable identifiers.')
            ids.add(rid)
            nu = reaction['stoichiometry']
            if not isinstance(nu, dict) or set(nu) != components:
                raise ValueError('Stoichiometry must cover exactly the volume components.')
            nu = {c: coefficient(n) for c, n in nu.items()}
            if not any(n < 0 for n in nu.values()) or not any(n > 0 for n in nu.values()):
                raise ValueError('A reaction needs both reactants and products.')
            if any(sum(row[c]*nu[c] for c in components) != 0 for row in elements.values()):
                raise ValueError('Reaction violates declared elemental or charge conservation: '+rid)
            if sum(molar_masses[c]*nu[c] for c in components) != 0:
                raise ValueError('Reaction violates total mass conservation with the declared molar masses: '+rid)
            orders = reaction['orders']
            if not isinstance(orders, dict) or set(orders) - components or any(type(n) is not int or not 0 <= n <= 6 for n in orders.values()):
                raise ValueError('Concentration orders must be integers from zero to six.')
            order = sum(orders.values())
            unit = f'(mol/m3)^{1-order}/s'
            if datum(model, reaction['rateConstantDataId'], unit) < 0:
                raise ValueError('The forward rate constant must be nonnegative; declare reverse reactions separately.')
            if 'arrhenius' in reaction:
                activation = reaction['arrhenius']
                keys(activation, ['energyDataId', 'temperatureDataId'])
                datum(model, activation['energyDataId'], 'J/mol')
                if datum(model, activation['temperatureDataId'], 'K') <= 0:
                    raise ValueError('The Arrhenius reference temperature must be positive.')
            # Declared rate factors (version 3). Dimensionless by construction:
            # the rate-constant unit above stays the mass-action unit of the orders.
            factors = reaction.get('factors')
            # A present `factors` is a list of one to four factors; `null` is not "no factors", and the
            # TypeScript reader already refuses it, so both readers refuse the same documents (review, M1).
            if 'factors' in reaction:
                if not isinstance(factors, list) or not 1 <= len(factors) <= 4:
                    raise ValueError('Declare between one and four rate factors: '+rid)
                taken = set()
                for factor in factors:
                    if not isinstance(factor, dict) or factor.get('kind') not in FACTORS:
                        raise ValueError('A rate factor declares one supported kind: '+rid)
                    required, optional = FACTORS[factor['kind']]
                    keys(factor, ['kind', *required], optional)
                    component = factor['componentId']
                    if component not in components:
                        raise ValueError('A rate factor names a component of its own volume: '+rid)
                    if (factor['kind'], component) in taken:
                        raise ValueError('Declare at most one factor of each kind per component: '+rid)
                    taken.add((factor['kind'], component))
                    if factor['kind'] == 'saturation':
                        # The saturation factor is deduced from a catalytic site balance, and the mechanism
                        # recorded there is one substrate on one site. Two substrates binding the same site
                        # (ordered, random or ping-pong) is a different mechanism that is not recorded yet, and
                        # a product of two one-substrate factors is not that mechanism (review of 2056f3a4, B3).
                        if sum(1 for other in factors if other.get('kind') == 'saturation') > 1:
                            raise ValueError('Declare at most one saturation factor per reaction; the mechanism of two '
                                             'substrates on one site is not recorded yet: '+rid)
                        # A nonzero mass-action order in the saturating component would multiply the deduced
                        # factor by that concentration again, silently giving another law (review, H1).
                        if reaction['orders'].get(component, 0) != 0:
                            raise ValueError('A component with a saturation factor carries no mass-action order; the '
                                             'factor already holds its concentration: '+rid)
                    for field in FACTOR_DATA:
                        if field in factor and datum(model, factor[field], 'mol/m3') <= 0:
                            raise ValueError('Rate-factor concentrations must be positive: '+rid)
        # A second reaction whose stoichiometry is a negative multiple of the first is its reverse law: the same
        # chemical change read backwards, written with another extent. Beside a factored forward law the pair has
        # a zero, but that zero is not the chemical equilibrium of the declared mechanism, because detailed
        # balance fixes the ratio of the two laws including the factors (review of 2056f3a4 M2). The exact
        # negation is only one of those multiples: twice it, or half of it, is the same law (review of 59836739,
        # N4), so the comparison is made up to a negative factor.
        factored = [r for r in entry['reactions'] if r.get('factors')]
        for forward in factored:
            for other in entry['reactions']:
                if other is forward:
                    continue
                if negative_multiple(forward['stoichiometry'], other['stoichiometry']):
                    raise ValueError('Reaction '+other['id']+' is the reverse stoichiometry of '+forward['id']+', which '
                                     'declares rate factors: the zero of the pair is not the chemical equilibrium of the '
                                     'declared mechanism, so the reverse law of a factored reaction is not admitted.')
    return value


def negative_multiple(forward, other):
    """Whether `other` is `forward` read backwards: the same ratios with a negative factor.

    Every component of the two declarations is compared, absent ones as zero. A component that one of them
    consumes or produces and the other leaves alone breaks the proportion, so the two are then different
    chemical changes and not a reverse pair.
    """
    ratio = None
    for component in set(forward) | set(other):
        here = coefficient(forward.get(component, '0'))
        there = coefficient(other.get(component, '0'))
        if here == 0 and there == 0:
            continue
        if here == 0 or there == 0:
            return False
        if ratio is None:
            ratio = there/here
        elif there/here != ratio:
            return False
    return ratio is not None and ratio < 0
