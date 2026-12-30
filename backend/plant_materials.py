"""The columns of the table of materials of a plant: what the person gave and what the Engine calculated, in mass and in moles.

A column says its state and never invents a number: an absent value is None, never zero.
- `not_given`: neither composition nor amount.
- `incomplete`: something is missing, or a conversion between mass and moles has no property data.
- `contradictory`: what is written cannot be true, such as fractions that add up to 1.5 or an amount in bar.
- `complete`: every value of the column follows from what is given, or from the published result.
Amounts of each substance exist only for a composition that adds up to one. Such a composition is given in mass and in moles;
any other is shown in the basis in which it was written, and `basis` says so.
"""
import math

from core.termodinamica import derived_bridge as bridge
from core.unidades import ErrorUnidad, a_SI, desde_SI, interpretar, magnitudes_de

SUM_TOLERANCE = 1e-6
BASES = ('mass', 'mole')
FLOW = {'caudal_masico': ('mass', 'kg/h'), 'caudal_molar': ('mole', 'kmol/h'), 'masa': ('mass', 'kg'), 'cantidad': ('mole', 'kmol')}
UNIT = {('mass', True): 'kg/h', ('mole', True): 'kmol/h', ('mass', False): 'kg', ('mole', False): 'kmol'}


def quantity(value, *names):
    """(value in SI, name of the quantity). ValueError with the reason when the unit is of another kind."""
    try:
        reading = interpretar(value['unit'])
        found = [n for n in names if n in magnitudes_de(reading['dimension'])]
        number = float(a_SI(float(value['text']), value['unit']))
    except (ErrorUnidad, ValueError, OverflowError) as error:
        raise ValueError(f'"{value.get("text")} {value.get("unit")}" cannot be read.') from error
    if not found:
        raise ValueError(f'"{value["unit"]}" is not a unit for it.')
    if not math.isfinite(number):
        raise ValueError(f'"{value["text"]} {value["unit"]}" is too large.')
    return number, found[0]


def composition(material, substances):
    """({substance: fraction} of what can be read, their sum or None, [reason])."""
    parts, wrong = {}, []
    for key, value in material['composition']['fractions'].items():
        try:
            number, _ = quantity(value, 'adimensional')
            if number < 0:
                raise ValueError('It is negative.')
            parts[key] = number
        except ValueError as error:
            wrong.append(f'Fraction of {substances[key]["name"]}: {error}')
    total = math.fsum(parts.values()) if parts else None
    if not wrong and total is not None and abs(total - 1) > SUM_TOLERANCE:
        wrong.append(f'Its fractions add up to {total:.6g}, not 1.')
    return parts, total, wrong


def amount(material):
    """(SI value, quantity) of the written amount, or None when it is not given."""
    if material['amount'] is None:
        return None
    value, kind = quantity(material['amount'], *FLOW)
    if value < 0:
        raise ValueError('The amount is negative.')
    return value, kind


def molar_masses(package, substances, keys):
    """{substance: kg/mol}, or None when the package has no data for one of them."""
    species = [substances[k]['cas'] for k in keys]
    if not package or not all(species):
        return None
    try:
        return dict(zip(keys, bridge.molar_masses(package['id'], tuple(species), True)))
    except bridge.DerivedThermoError:
        return None


def _column(identity, source, state, basis, problems, total, unit, fractions, amounts, substances, addition):
    share = lambda key: {'substance': key, 'amount': amounts.get(key), 'fraction': fractions.get(key), 'percent': None if fractions.get(key) is None else 100 * fractions[key]}
    return {'id': identity, 'source': source, 'state': state, 'basis': basis, 'problems': problems, 'unit': unit, 'total': total,
            'fraction': addition, 'percent': None if addition is None else 100 * addition, 'shares': [share(key) for key in substances]}


def given(material, substances, package, basis):
    """The column of one raw material in `basis`, or in its own basis when it cannot be converted."""
    written = material['composition']['basis']
    unknown = 'the property package has no data' if package else 'no property package is chosen'
    parts, addition, wrong = composition(material, substances)
    missing, problems = [], list(wrong)
    try:
        flow = amount(material)
    except ValueError as error:
        flow = None
        problems.append(f'Amount: {error}')
    contradictory = bool(problems)
    if addition is not None and addition < 1 - SUM_TOLERANCE and len(wrong) == 1 and len(problems) == 1 and any(k not in parts for k in substances):
        contradictory = False       # the rest can belong to the substances without a fraction
    if not material['composition']['fractions']:
        missing.append('Its composition is not given.')
    if material['amount'] is None:
        missing.append('Its amount is not given.')
    if len(missing) == 2:
        return _column(material['id'], 'given', 'not_given', basis, missing, None, None, {}, {}, substances, None)
    whole = bool(parts) and not wrong
    fractions, amounts, total, unit, stated = dict(parts), {}, None, None, written if parts else FLOW[flow[1]][0] if flow else basis
    if flow:
        kind, unit = FLOW[flow[1]]
        total = float(desde_SI(flow[0], unit))
    if whole:
        fractions = {k: v / addition for k, v in parts.items()}
        masses = molar_masses(package, substances, [k for k, v in fractions.items() if v > 0])
        if masses is None:
            # Without molar masses the column stays as written; its amounts follow only when both are of the same kind.
            if flow and FLOW[flow[1]][0] == written:
                amounts = {k: v * total for k, v in fractions.items()}
            elif flow:
                missing.append('Its amount and its composition are not both in mass or both in moles, and ' + unknown + ' to convert them.')
            if written != basis:
                missing.append(f'It is shown by {"mass" if written == "mass" else "moles"}: {unknown} to convert it.')
        else:
            mean = lambda x: math.fsum(v * masses[k] for k, v in x.items() if v > 0)
            moles = fractions
            if written == 'mass':
                per = {k: v / masses[k] if v > 0 else 0. for k, v in fractions.items()}
                moles = {k: v / math.fsum(per.values()) for k, v in per.items()}
            if basis != written:
                fractions = moles if basis == 'mole' else {k: v * masses[k] / mean(moles) if v > 0 else 0. for k, v in moles.items()}
            stated = basis
            if flow:
                kind, rate = FLOW[flow[1]][0], flow[1].startswith('caudal')
                value = flow[0] if kind == basis else flow[0] / mean(moles) if basis == 'mole' else flow[0] * mean(moles)
                unit = UNIT[basis, rate]
                total = float(desde_SI(value, unit))
                amounts = {k: v * total for k, v in fractions.items()}
        addition = 1.
    state = 'contradictory' if contradictory else 'incomplete' if missing and not (whole and amounts) or problems else 'complete'
    return _column(material['id'], 'given', state, stated, [*problems, *missing], total, unit, fractions, amounts, substances, addition)


def given_columns(materials, substances, package):
    return {basis: [given(m, substances, package, basis) for m in materials if m['role'] == 'raw_material'] for basis in BASES}


def calculated_columns(streams, substances):
    """The columns of the calculated streams (`rage.plant-result`), by the identity of each stream."""
    out = {}
    for basis in BASES:
        unit, flow, fraction = UNIT[basis, True], {'mass': 'massFlow', 'mole': 'molarFlow'}[basis], basis + 'Fraction'
        rows = out[basis] = []
        for stream in streams:
            parts = {p['substance']: p for p in stream['substances']}
            outside = [s['name'] for k, s in substances.items() if k not in parts]
            empty = any(p[fraction] is None for p in parts.values())
            rows.append(_column(stream['id'], 'calculated', 'incomplete' if empty else 'complete', basis,
                                (['Nothing flows in this stream, so it has no composition.'] if empty else [])
                                + ([f'The published units of this stream do not include {", ".join(outside)}.'] if outside else []),
                                float(desde_SI(stream[flow], unit)), unit, {k: p[fraction] for k, p in parts.items()},
                                {k: float(desde_SI(p[flow], unit)) for k, p in parts.items()}, substances,
                                None if empty else math.fsum(p[fraction] for p in parts.values())))
    return out
