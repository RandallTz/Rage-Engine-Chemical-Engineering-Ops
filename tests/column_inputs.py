"""The two recorded units of a distillation column: an equilibrium stage and a total condenser with its reflux drum.

- The stage is the generic stage of tests/demo02_column.py, with ethanol and water and the size of the other process units. Trays,
  feed stage and reboiler are this one deduction with other data: a feed rate and a heat duty.
- The condenser is the vessel with two outlets of tests/mixing_inputs.py (component mass, first law, momentum of both outlet paths,
  ratio control of the second one) with three other premises: its boundary exchanges heat, its contents are at the stable
  equilibrium of the package (so nothing says beforehand that they are liquid), and the entering stream is a vapour. No vapour
  leaves it. The cooling duty is a recorded control law on the temperature of the liquid.

No balance, terminal formula or closure value is written here: only premises, definitions, control laws and data.
"""
import sympy as sp

import demo02_column as cascade
import mixing_inputs as mixing
from derived_closure_inputs import OWNER, T, _datum
from flowsheet_inputs import DRUM4

SUBSTANCES = (('ethanol', 'C2H6O', '64-17-5'), ('water', 'H2O', '7732-18-5'))
STABLE = {'cantidad': 'sin_restriccion', 'cambioInterno': 'permitido', 'evaluacion': 'equilibrio_estable'}
DOWNCOMER = {
    'kind': 'empirical correlation',
    'citation': 'Blasius smooth-pipe law f_D = 0.316 Re^(-1/4)',
    'validRange': 'Hydraulically smooth circular section, 4e3 <= Re <= 1e5. Liquid flows of 0.05 to 3 kg/s and a viscosity of about 0.3 to 0.6 mPa s (estimate, '
                  '350-373 K) give Re of about 3e3 to 2e5 and f_D of 0.015 to 0.043. The wall is then at most 6 % of the loss of the path, so the constant 0.024 changes the '
                  'liquid level by a few percent and no stream of a steady state.'}
STAGE = dict(cascade.DEMO, substances=SUBSTANCES, m0=(30., 120.), T0=356., feed=0.5, zF=(0.1, 0.9), TF=340., PF=2e5, Q=0., vent=1., area=0.5,
             pipeArea=2.5e-3, length=1., loss=11., F0=2., tf=4000., friction={'darcyFriction': 0.024, 'source': DOWNCOMER},
             liquidIn=dict(rate=1.5, T=340., P=101325., z=(0.2, 0.8)), vapourIn=dict(rate=0.5, T=380., P=101325., z=(0.4, 0.6)))
CONDENSER = {**DRUM4, 'names': ('ethanol', 'water'), 'species': ('64-17-5', '7732-18-5'), 'policy': STABLE, 'formationReference': False, 'm0': (100., 20.),
             'zF': (0.1, 0.9), 'TF': 380., 'T0': 345., 'feed': 0.5, 'area': 0.5, 'length': 0.5, 'loss': 24., 'pipeArea': 1e-3, 'pipeArea2': 6e-3, 'length2': 0.5,
             'loss2': 4., 'split': 0.25, 'Pout2': 101325., 'tau': 60., 'F0': 0.375, 'F02': 0.125, 'reflux_T': 345., 'gain': 2e4, 'tf': 4000.,
             'friction': mixing.PROCESS_PATH}


def author_stage(data=STAGE, method='bdf'):
    model, out = cascade.author_stage(data, method)
    model.update(id='column-stage', nombre='Equilibrium stage of a column (equipment)')
    return model, out


def reflux_temperature(author, owner):
    """The cooling duty of the condenser: what the entering stream brings above the leaving liquid, corrected by the temperature error."""
    q, f = author.quantity, lambda name: sp.Function(name)(T)
    for name, unit in (('refluxTemperature', 'K'), ('coolingGain', 'W/K')):
        author.append('declare_symbol', family='energy', name=name, unit=unit)
    leaving = f"{q(f(f'phase_h__{owner}__L'))}/{q(f(f'phase_M__{owner}__L'))}"
    return author.relation(
        q(f('energy_heat_rate__' + owner)),
        f"feedRate*({leaving}-{q(f('inlet_specific_enthalpy__feed'))})+coolingGain*(refluxTemperature-{q(f('T__' + owner))})",
        'Temperature control: the coolant takes the enthalpy difference between the entering stream and the liquid that leaves, and corrects the '
        'temperature error in proportion to a declared gain. In steady state the first law then leaves no error. Premise: the coolant can take that heat at once',
        'energy', 'constitutive')


def author_condenser(data=CONDENSER, method='bdf'):
    author_heat = lambda author, owner: reflux_temperature(author, owner)
    model, out = mixing.author_splitter(data, method, heat_builder=author_heat)
    model['template']['ports'].append({'id': 'heat', 'volumeId': OWNER, 'direction': 'inlet', 'kind': 'heat', 'boundary': {'type': 'term', 'id': 'calor'},
                                       'variables': {'power': {'unitSI': 'W'}}})
    _, named = mixing._quantity(model)
    for name, key, value, unit in (('refluxTemperature', 'solve.TR', data['reflux_T'], 'K'), ('coolingGain', 'solve.gain', data['gain'], 'W/K')):
        model['motores']['derivedExecution']['parameters'][named(name)] = _datum(model, key, value, unit)
    # The size of what the drum holds, as in the stages: with 1 kg, columns of many stages or much reflux were refused as ill-conditioned.
    return mixing._finish(model, 'total-condenser', 'Total condenser and reflux drum (equipment)', mass=100), out
