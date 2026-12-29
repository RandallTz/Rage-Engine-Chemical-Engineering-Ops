"""Darcy friction factors that depend on the Reynolds number, each with the range where it holds.

`record_friction` writes the three rows that a model needs with the ordinary workbench operations: the Reynolds
number of the path, the factor as a constitutive relation with its source, and the interval of the Reynolds number.
The interval is a recorded domain, so a run is refused outside it at the start and stops where the flow leaves it.
`core/compilador/provider_admission.py` refuses a factor that depends on the flow without that interval.
"""
from dataclasses import dataclass

PROVIDER = 'friction_factor_provider'


@dataclass(frozen=True)
class FrictionLaw:
    key: str
    text: str                   # of the Reynolds number, named {Re}
    lower: str                  # Reynolds number, exact decimals
    upper: str
    citation: str

    def value(self, reynolds):
        numerator, power = {'laminar': (64., 1.), 'blasius': (.316, .25)}[self.key]
        return numerator/reynolds**power

    @property
    def source(self):
        return {'kind': PROVIDER, 'citation': self.citation, 'validRange': f'Fully developed flow in a straight circular smooth path, Reynolds number from {self.lower} to {self.upper}', 'table': self.key}


LAWS = {law.key: law for law in (
    # 64/Re has no value at rest, so the recorded range starts at a small Reynolds number instead of zero.
    FrictionLaw('laminar', '64/{Re}', '1', '2100', "Hagen-Poiseuille law; upper limit as in Bird, Stewart and Lightfoot, Transport Phenomena, 2nd ed., section 2.3"),
    FrictionLaw('blasius', '0.316/{Re}^0.25', '4000', '100000', "Blasius smooth-pipe law; range as in Perry's Chemical Engineers' Handbook, 8th ed., section 6"),
)}


def record_friction(append, law, factor, reynolds, flow, diameter, viscosity, family='momentum'):
    """Record Re = 4|F|/(pi D mu), its range and the factor. Quantities are workbench identities. Returns both rows."""
    number = append('declare_relation', family, left=reynolds, right=f'4*abs({flow})/(pi*{diameter}*{viscosity})', relationKind='definition',
                    reason='Definition: Reynolds number of a circular path, rho v D / mu with v = F / (rho A)')
    append('declare_domain', family, sources=[number], symbol=reynolds, domain='interval', lower=law.lower, upper=law.upper, lowerOpen=False, upperOpen=False,
           reason='Reynolds numbers where the friction law holds')
    row = append('declare_relation', family, left=factor, right=law.text.format(Re=reynolds), relationKind='constitutive', source=law.source,
                 reason='Darcy friction factor from the Reynolds number')
    return number, row
