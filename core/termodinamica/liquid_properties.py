"""Liquid density and viscosity of a component of the declared package, as laws that a model records.

A provider gives a law, not a number: its expression, its coefficients, its source and the temperatures where it
holds. `record_liquid_property` writes it with the ordinary workbench operations, a constitutive relation with its
source and an interval domain on the temperature. So the law is read, substituted, stored and enforced like any
other recorded relation, and `core/compilador/provider_admission.py` checks that it is still the provider's law.

- Density: the liquid volume that the package itself uses, rho = M / v_L. The UNIFAC packages take v_L constant.
- Viscosity: Perry's table 2-313 (DIPPR equation 101) for the same component. No package of the Engine has a
  viscosity, and no mixing rule is offered: the law belongs to one component.
"""
import math
from dataclasses import dataclass

PROVIDER = 'liquid_property_provider'
PROPERTIES = {'density': 'kg/m3', 'viscosity': 'Pa*s'}


class PropertyError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class LiquidLaw:
    property: str
    package: str
    component: str              # CAS number
    constants: tuple            # ((role, value in SI, unit), ...): the data that the recorded law reads
    exponents: tuple            # coefficients of ln(viscosity), or () for the density
    lower: float                # K
    upper: float                # K
    citation: str

    @property
    def key(self):
        return ':'.join((self.property, self.package, self.component))

    @property
    def unit(self):
        return PROPERTIES[self.property]

    def value(self, temperature):
        """SI value; outside its range the law has none."""
        if not self.lower <= temperature <= self.upper:
            raise PropertyError('property_range', f'The {self.property} of {self.component} is known from {self.lower:g} K to {self.upper:g} K; {temperature:g} K was asked.')
        if self.property == 'density':
            values = {role: value for role, value, _ in self.constants}
            return values['molarMass']/values['molarVolume']
        c1, c2, c3, c4, c5 = self.exponents
        return math.exp(c1 + c2/temperature + c3*math.log(temperature) + c4*temperature**c5)

    def expression(self, temperature, names):
        """The law as workbench text; `names` {role: name of the declared symbol that holds that constant}."""
        if self.property == 'density':
            return f"{names['molarMass']}/{names['molarVolume']}"
        kelvin = names['kelvin']
        c1, c2, c3, c4, c5 = map(repr, self.exponents)
        text = f"({c1})+({c2})*{kelvin}/{temperature}+({c3})*log({temperature}/{kelvin})"
        if self.exponents[3]:
            text += f"+({c4})*({temperature}/{kelvin})^{self.exponents[4]:g}"
        return f"{names['viscosityUnit']}*exp({text})"

    @property
    def source(self):
        return {'kind': PROVIDER, 'citation': self.citation, 'validRange': f'Saturated or compressed liquid of the pure component, {self.lower:g} K to {self.upper:g} K', 'table': self.key}


def liquid_law(property, package, component):
    """The law of one component (CAS number) of a package, or a `PropertyError` that says what is missing."""
    if property not in PROPERTIES:
        raise PropertyError('property_unknown', 'A liquid property provider gives the density or the viscosity.')
    from core.termodinamica.derived_bridge import DerivedThermoError, _system
    try:
        system = _system(package, [component], liquid_only=False)
    except DerivedThermoError as error:
        raise PropertyError('property_component', f'The package {package} does not admit the component {component}: {error}') from error
    species = getattr(system, 'esp', None)
    if not species:
        raise PropertyError('property_package', f'The package {package} has no constant liquid volume: its density depends on temperature and pressure. Use its closure.')
    species = species[0]
    if property == 'density':
        lower, upper = species.T_rango
        return LiquidLaw(property, package, component, (('molarMass', float(species.M), 'kg/mol'), ('molarVolume', float(system.vL[0]), 'm3/mol')), (), float(lower), float(upper),
                         f'Constant liquid molar volume of the package {package}: {species.fuente_vL}')
    from chemicals import viscosity
    if not hasattr(viscosity, 'mu_data_Perrys_8E_2_313'):
        viscosity._load_mu_data()
    table = viscosity.mu_data_Perrys_8E_2_313
    if component not in table.index:
        raise PropertyError('property_missing', f"Perry's table 2-313 has no liquid viscosity of {component}.")
    row = table.loc[component]
    return LiquidLaw(property, package, component, (('viscosityUnit', 1., 'Pa*s'), ('kelvin', 1., 'K')), tuple(float(row['C' + str(i)]) for i in range(1, 6)), float(row['Tmin']), float(row['Tmax']),
                     "Perry's Chemical Engineers' Handbook, 8th ed., table 2-313, DIPPR equation 101 (chemicals mu_data_Perrys_8E_2_313)")


def vapour_pressure(package, component, temperature):
    """Vapour pressure [Pa] of the pure component in the package, or None outside its range."""
    from core.termodinamica.derived_bridge import _system
    species = _system(package, [component]).esp[0]
    lower, upper = species.T_psat
    return float(species.Psat(temperature)) if lower <= temperature <= min(upper, species.Tc) else None


def component_law(property, model, package_id, component_id):
    """The law for a component and a package as the common model declares them."""
    package = next((p for p in model['termodinamica']['paquetes'] if p['id'] == package_id), None)
    if package is None:
        raise PropertyError('property_package', f'The model declares no package {package_id}.')
    component = next((c for c in model['componentes'] if c['id'] == component_id), None)
    cas = (component or {}).get('identidadQuimica', {}).get('cas')
    if not cas:
        raise PropertyError('property_component', f'Component {component_id} has no chemical identity (CAS number).')
    return liquid_law(property, package['modelo']['id'], cas)


def record_liquid_property(append, law, quantity, names, temperature=None, family='thermodynamics'):
    """Record the law of `quantity`, and its temperature range when the law holds the temperature. Returns the relation.

    `append(kind, family, **fields)` is that of a workbench session and returns the identity of the new row; the
    quantities are workbench identities. `names` {role of law.constants: declared symbol}, whose data are law.constants.
    The density of a package with constant liquid volumes holds no temperature, so it has no range to enforce.
    """
    row = append('declare_relation', family, left=quantity, right=law.expression(temperature, names), relationKind='constitutive', source=law.source,
                 reason=f'Liquid {law.property} of the declared component')
    if law.exponents:
        append('declare_domain', family, sources=[row], symbol=temperature, domain='interval', lower=repr(law.lower), upper=repr(law.upper),
               lowerOpen=False, upperOpen=False, endpointUnit='K', reason=f'Temperatures where the {law.property} law holds')
    return row
