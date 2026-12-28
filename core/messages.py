"""English text for errors of the shared expression parser and units service.

Both modules also serve the /motor backends, which match on their published
text, so the common Engine translates them where it reports them.
"""
import re

_RULES = [(re.compile(pattern), text) for pattern, text in (
    (r"^Falta un valor o expresión\.$", "a value or expression is missing"),
    (r"^La expresión es demasiado larga\.$", "the expression is too long"),
    (r"^Símbolo no permitido en «(.*)»\.$", r"symbol not allowed in '\1'"),
    (r"^Demasiadas operaciones\.$", "the expression has too many operations"),
    (r"^Expresión incompleta\.$", "the expression is incomplete"),
    (r"^Falta cerrar el paréntesis\.$", "a closing parenthesis is missing"),
    (r"^Falta cerrar la función\.$", "a function is not closed"),
    (r"^Número no finito\.$", "a number is not finite"),
    (r"^(\S+) necesita paréntesis\.$", r"\1 needs parentheses"),
    (r"^Cantidad de argumentos no admitida\.$", "wrong number of function arguments"),
    (r"^Variable no admitida: (\S+)\. Usa (.*)\.$", r"variable \1 is not available here; use \2"),
    (r"^Variable no admitida: (\S+)\. Este dato debe ser constante\.$", r"variable \1 is not available here; this datum must be constant"),
    (r"^Operación o paréntesis inesperado\.$", "unexpected operation or parenthesis"),
    (r"^Operación desconocida (\S+)\.$", r"unknown operation \1"),
    (r"^La expresión no es evaluable aquí \((.*)\)\.$", r"the expression cannot be evaluated (\1)"),
    (r"^La expresión produjo un número complejo\.$", "the expression gives a complex number"),
    (r"^La expresión produjo un valor no finito\.$", "the expression gives a value that is not finite"),
    (r"^(\S+) no es derivable de forma continua\.$", r"\1 has no continuous derivative"),
    (r"^Sin derivada para (\S+)\.$", r"\1 has no derivative"),
    (r"^unidad requerida$", "a unit is required"),
    (r"^unidad no reconocida: (.*)$", r"unknown unit \1"),
    (r"^dimensión fuera de las bases SI en (.*): (.*)$", r"unit \1 uses a dimension outside the SI bases: \2"),
    (r"^magnitud desconocida: (.*)$", r"unknown quantity \1"),
)]


def english(error):
    """Message of the error in English; text without a rule is returned unchanged."""
    text = str(error)
    for pattern, replacement in _RULES:
        if pattern.match(text):
            return pattern.sub(replacement, text)
    return text
