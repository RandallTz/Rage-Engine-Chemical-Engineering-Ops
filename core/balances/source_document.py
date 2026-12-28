"""Balance equations of a nonspatial matter model with named, dimensioned parameters.

Transform needs the equations before their data are replaced by numbers. The
balance engine derives them from the recorded assumptions as usual; this module
only changes how a datum is read:

  - a constant datum becomes a parameter in SI, with the dimension of its unit;
  - a literal inside an expression that carries a dimension becomes a parameter
    with the dimension the unit of the datum requires (one consistent reading:
    the sheet gives its literals no dimension);
  - a zero datum removes its term.

A datum used in several places keeps one set of parameters while its variables
mean the same quantities; `m` read for another component is another expression.
The validity conditions of the generator (positive V and rho, nonnegative gross
rates) travel with the equations, written with the same parameters.

Symbol, equation and term identities are those of the documents written earlier
by the browser (frontend/app/adimensionalizacion/desdeMotor.ts), so saved
transformation selections keep resolving. The nondimensionalization core checks
every dimension again.
"""
import json
import math
import re
from fractions import Fraction

from core import expresiones_motor as ex
from core import unidades as un
from core.messages import english
from core.modelo import leer_modelo_comun

from .generador import DIM, NoGenerable, _Generador, _tiene_variables, div, es_cero, fun, num, prod, sim, suma

FORMAT = "rage.source-document"
_RANK = {"entrada": 0, "salida": 1, "resto": 2, "generacion": 3, "consumo": 4}
_LETTER = {"generacion": "g", "consumo": "k", "resto": "Fr"}
_UNITS = (("M", "kg"), ("L", "m"), ("T", "s"))


def _add(a, b, k=1):
    out = {key: a.get(key, Fraction(0)) + k * b.get(key, Fraction(0)) for key in {**a, **b}}
    return {key: value for key, value in out.items() if value}


def _scale(a, k):
    return {key: value * k for key, value in a.items() if value * k}


def _unit(dim):
    parts = []
    for key, unit in _UNITS:
        e = dim.get(key, Fraction(0))
        if e:
            parts.append(unit if e == 1 else f"{unit}^{e.numerator}" if e.denominator == 1 else f"{unit}^({e})")
    return "*".join(parts)


def _text(value):
    return str(int(value)) if value == int(value) and abs(value) < 1e15 else repr(value)


def _rational(tree):
    """Exact value of a constant expression made of decimals and arithmetic, else None."""
    if tree[0] == "num":
        return Fraction(repr(tree[1]))
    if tree[0] == "var":
        return None
    a = [_rational(x) for x in tree[2]]
    if any(x is None for x in a):
        return None
    if tree[1] == "neg":
        return -a[0]
    if tree[1] in ("+", "-", "*"):
        return a[0] + a[1] if tree[1] == "+" else a[0] - a[1] if tree[1] == "-" else a[0] * a[1]
    return a[0] / a[1] if tree[1] == "/" and a[1] else None


def _exponent(q):
    """Tree the core reads back as exactly q: a decimal when it is one, else a quotient."""
    if q == Fraction(repr(float(q))):
        return num(float(q))
    return div(num(float(q.numerator)), num(float(q.denominator)))


def _flat(kind, tree):
    return [y for x in tree["argumentos"] for y in _flat(kind, x)] if tree["tipo"] == kind else [tree]


def _product(*args):
    return prod(*(y for x in args for y in _flat("producto", x)))


def _sum(args):
    return suma(*(y for x in args for y in _flat("suma", x)))


def _negate(tree):
    return _product(num(-1), tree)


def _alias_dimension(name):
    key = "t" if name == "t" else "V" if name[0] == "V" else "rho" if name.startswith("rho") else "m"
    return {k: Fraction(v) for k, v in {"t": {"T": 1}, "V": {"L": 3}, "rho": {"M": 1, "L": -3}, "m": {"M": 1}}[key].items()}


def _variables(tree):
    return {tree[1]} if tree[0] == "var" else {x for y in tree[2] for x in _variables(y)} if tree[0] == "op" else set()


def _contains(tree, target):
    if tree is target:
        return True
    children = [v for v in tree.values() if isinstance(v, dict)] + tree.get("argumentos", [])
    return any(_contains(x, target) for x in children)


class _SourceDocument(_Generador):
    def __init__(self, model):
        super().__init__(model)
        m = self.m
        if len(m["volumenes"]) != 1 or m["intercambios"]:
            raise NoGenerable("the scaling adapter supports one control volume; coupled volumes are not connected yet")
        volume = m["volumenes"][0]
        if volume["balances"]["energia"] or not volume["balances"]["materia"]:
            raise NoGenerable(f"volume {volume['id']}: the scaling adapter supports the matter balance only")
        if volume["inicial"].get("cantidades", {}).get("base") == "molar" or any(s["materia"]["base"] == "molar" for s in m["corrientes"]):
            raise NoGenerable(f"volume {volume['id']}: the scaling adapter reads mass or volume data; declare the molar data as masses")
        many = len(volume["componenteIds"]) > 1
        self.suffix = {c: "_" + re.sub(r"[^A-Za-z0-9]", "", self.comp[c]["simbolo"]) if many else "" for c in volume["componenteIds"]}
        if many and len(set(self.suffix.values())) != len(self.suffix):
            raise NoGenerable("componentes: the component symbols must differ in their letters or digits to name the scaled variables")
        self.names = {f"V_{volume['id']}": "V"}
        self.bases, self.roles = {}, {}               # place where a datum is read -> its name and role
        for c, suffix in self.suffix.items():
            symbol = self.comp[c]["simbolo"]
            self.names[f"m_{symbol}_{volume['id']}"] = f"m{suffix}"
            self.names[f"rho_{symbol}_{volume['id']}"] = f"rho{suffix}"
            for role, letter in _LETTER.items():
                self._role(f"volumenes.{volume['id']}.terminos.{role}.{c}", letter + suffix, c, role)
        self._role(f"datos.{volume.get('volumenDatoId')}", "V", None, None)
        self._role(f"datos.{volume.get('densidadDatoId')}", "rho", None, None)
        for s in m["corrientes"]:
            if s["materia"]["modo"] != "por_componente":
                raise NoGenerable(f"stream {s['id']}: the scaling adapter reads one flow per component")
            role = "entrada" if s["hasta"] is not None else "salida"
            letter = "Q" if s["materia"]["base"] == "volumetrica" else "F"
            for c in s["componenteIds"]:
                self._role(f"corrientes.{s['id']}.materia.caudalIds.{c}",
                           f"{letter}{role[0] if role == 'entrada' else 's'}{str(s['id']).split('.')[-1]}{self.suffix[c] if letter == 'F' else ''}", c, role)
        self.occupied, self.values, self.descriptions = {"t"}, {}, {}
        self.constants, self.read, self.places, self.terms = {}, {}, {}, []

    def _role(self, place, base, component, role):
        self.bases[place] = base
        self.roles[place] = (component, role)

    # --- symbols -------------------------------------------------------------------------
    def campo(self, sid, dim, unidad):
        name = self.names[sid]
        self.occupied.add(name)
        super().campo(name, dim, unidad)
        return sim(name)

    def _parameter(self, base, value, dim, description, path):
        clean = re.sub(r"[^A-Za-z0-9_]", "", base) or "p"
        name, k = clean if clean[0].isalpha() else f"p{clean}", 2
        while name in self.occupied:
            name, k = f"{clean}{k}", k + 1
        self.occupied.add(name)
        unit = _unit(dim)
        # The units service reads exponents with denominators up to 1000.
        readable = all(max(abs(x.numerator), x.denominator) <= 1000 for x in dim.values())
        if not readable or un.interpretar(unit)["dimension"] != dim:
            raise NoGenerable(f"{path}: its exponent gives a coefficient unit that cannot be written exactly; use a simpler exponent")
        self.simbolos.append({"id": name, "nombre": name, "rol": "parametro",
                              "dimension": {k: {"n": v.numerator, "d": v.denominator} for k, v in dim.items()}, "unidad": unit or None,
                              "constante": True, "dependeDe": [], "signo": "positivo" if value > 0 else "negativo" if value < 0 else "cero"})
        self.values[name] = {"valor": _text(value), "unidad": unit}
        self.descriptions[name] = description
        return sim(name)

    def valor_constante(self, e):
        return self.constants[e["id"]] if e["tipo"] == "simbolo" and e["id"] in self.constants else super().valor_constante(e)

    def dato(self, did, magnitud, local=None, ruta=None):
        tree, alias, unit, path = self._leer_dato(did, magnitud, local, ruta)
        if path in self.places:
            return self.places[path]
        # The same datum means the same expression only while its variables stand for the same quantities.
        meaning = json.dumps([did, {x: alias[x] for x in sorted(_variables(tree))}], sort_keys=True)
        if unit["desplazamiento"]:
            raise NoGenerable(f"{path}: the scaling adapter needs a unit without an offset")
        base = self.bases.get(path) or self._initial_base(did)
        result = dict(self.read[meaning] if meaning in self.read else self._parametrize(tree, alias, dict(unit["dimension"]), float(unit["factor"]), base, did, path))
        if not _tiene_variables(tree) and result["tipo"] == "simbolo":
            self.constants[result["id"]] = float(self.values[result["id"]]["valor"])
        self.read[meaning] = self.places[path] = result
        if self.roles.get(path, (None, None))[1]:
            self.terms.append((path, result))
        return result

    def _initial_base(self, did):
        ids = self.m["volumenes"][0]["inicial"]["cantidades"]["datoIds"]
        c = next((int(k) for k, v in ids.items() if v == did), None)
        return "p" if c is None else self.estado[(self.m["volumenes"][0]["id"], c)]["id"] + "0"

    # --- dimensional reading of one expression -------------------------------------------------
    def _parametrize(self, tree, alias, expected, factor, base, did, path):
        count = [0]

        def new(value, dim):
            count[0] += 1
            return self._parameter(base, value, dim, did if count[0] == 1 else f"{did} · coefficient {count[0]}, in {_unit(dim) or '1'}", path)

        def constant(x):
            if _tiene_variables(x):
                return None
            try:
                return ex.evaluar(x, {})
            except ex.ErrorExpresion as error:
                raise NoGenerable(f"{path}: {english(error)}") from error

        def exponent(x):
            value = constant(x)
            if value is None:
                return None
            exact = _rational(x)
            return Fraction(repr(value)) if exact is None else exact

        def dimension(x):
            """Dimension of a subexpression without literals (outside exponents), or None."""
            if x[0] == "num":
                return None
            if x[0] == "var":
                return _alias_dimension(x[1])
            op, a = x[1], x[2]
            if op in ("neg", "abs"):
                return dimension(a[0])
            if op in ("+", "-", "min", "max"):
                d = [dimension(y) for y in a]
                return d[0] if all(y is not None for y in d) else None
            if op in ("*", "/"):
                left, right = dimension(a[0]), dimension(a[1])
                return None if left is None or right is None else _add(left, right, 1 if op == "*" else -1)
            if op == "^":
                b, p = dimension(a[0]), exponent(a[1])
                return None if b is None or p is None else _scale(b, p)
            if op == "sqrt":
                b = dimension(a[0])
                return None if b is None else _scale(b, Fraction(1, 2))
            return {}

        def factors(x, k):
            if x[0] == "op" and x[1] in ("*", "/"):
                return factors(x[2][0], k) + factors(x[2][1], k if x[1] == "*" else -k)
            return [(x, k)]

        def term(x, target, scale):
            if x[0] == "op" and x[1] in ("+", "-"):
                left, right = (term(y, target, scale) for y in x[2])
                return _sum([left, _negate(right) if x[1] == "-" else right])
            if x[0] == "op" and x[1] == "neg":
                return _negate(term(x[2][0], target, scale))
            coefficient, rest = scale, []
            for y, k in factors(x, 1):
                value = constant(y)
                if value is None:
                    rest.append((y, k))
                elif k == -1 and value == 0:
                    raise NoGenerable(f"{path}: division by zero")
                else:
                    coefficient = coefficient * value if k == 1 else coefficient / value
            if not math.isfinite(coefficient):
                raise NoGenerable(f"{path}: its coefficient is not a finite number")
            if coefficient == 0:
                return num(0)
            # A factor with inner literals, such as (1 + 0.5 t), is read as dimensionless; the
            # coefficient takes the dimension the unit of the datum still needs.
            remaining, translated = target, []
            for y, k in rest:
                d = dimension(y) or {}
                remaining = _add(remaining, d, -k)
                z = atom(y, d)
                translated.append(z if k == 1 else {"tipo": "potencia", "base": z, "exponente": num(-1)})
            return _product(new(coefficient, remaining) if remaining else num(coefficient), *translated)

        def atom(x, target):
            if x[0] == "var":
                return alias[x[1]]
            if x[0] == "num":
                return num(x[1])
            op, a = x[1], x[2]
            if op in ("+", "-", "neg", "*", "/"):
                return term(x, target, 1.0)
            if op == "^":
                p = exponent(a[1])
                if p is None:
                    raise NoGenerable(f"{path}: an exponent that depends on variables has no dimensional reading")
                if p == 0:
                    return num(1)
                return {"tipo": "potencia", "base": term(a[0], _scale(target, 1 / p), 1.0), "exponente": _exponent(p)}
            if op == "sqrt":
                return {"tipo": "potencia", "base": term(a[0], _scale(target, 2), 1.0), "exponente": num(.5)}
            if op in ("sin", "cos", "exp", "log"):
                return fun(op, term(a[0], {}, 1.0))
            if op in ("abs", "min", "max"):
                return fun(op, *(term(y, target, 1.0) for y in a))
            raise NoGenerable(f"{path}: {op} has neither derivative nor scale and is not translated")

        return term(tree, expected, factor)

    # --- document ------------------------------------------------------------------------------
    def _ordered(self, tree, component):
        """Additive terms in the recorded order: ports, remaining boundary, generation, consumption."""
        data = [(_RANK[self.roles[did][1]], i, x) for i, (did, x) in enumerate(self.terms) if self.roles[did][0] == component]
        rows = []
        for position, item in enumerate(self._additive(tree, [x for *_, x in data])):
            rank, order, datum = next((d for d in data if _contains(item, d[2])), (9, position, None))
            parts = self._factors(item, datum)
            numbers = [x for x in parts if x is not datum and x["tipo"] == "numero"]
            others = [x for x in parts if x is not datum and x["tipo"] != "numero"]
            rows.append((rank, order, _product(*numbers, *([datum] if datum is not None else []), *others)))
        return suma(*(row[2] for row in sorted(rows, key=lambda row: row[:2])))

    def _additive(self, tree, data):
        """Top-level terms, without opening the sum inside a datum."""
        if tree["tipo"] == "suma" and not any(tree is x for x in data):
            return [y for x in tree["argumentos"] for y in self._additive(x, data)]
        return [tree]

    def _factors(self, tree, datum):
        if tree["tipo"] == "producto" and tree is not datum:
            return [y for x in tree["argumentos"] for y in self._factors(x, datum)]
        return [tree]

    def _modelo(self):
        volume = self.m["volumenes"][0]
        equations, conditions, states = [], [], []
        by_state = {e["izquierda"]["expresion"]["id"]: e for e in self.ecuaciones}
        initial = {c["ecuacion"]["izquierda"]["id"]: c["ecuacion"]["derecha"] for c in self.condiciones}
        for c in volume["componenteIds"]:
            u = self.estado[(volume["id"], c)]["id"]
            equations.append({**by_state[u], "id": f"balance{self.suffix[c]}", "derecha": self._ordered(by_state[u]["derecha"], c)})
            conditions.append({"id": f"inicial_{u}", "tipo": "inicial", "dominioId": "it",
                               "ecuacion": {"id": f"inicial_{u}-eq", "izquierda": sim(u), "derecha": initial[u]}})
            states.append({"componentId": c, "fieldId": u})
        study = self.m["estudio"]
        if not study or study["tipo"] != "temporal":
            raise NoGenerable("estudio: the scaling adapter needs a temporal study")
        tree, _, unit, path = self._leer_dato(study["tiempoId"], "tiempo", {}, None)
        if _tiene_variables(tree):
            raise NoGenerable(f"{path}: the final time must be a constant")
        try:
            final = ex.evaluar(tree, {}) * float(unit["factor"])
        except ex.ErrorExpresion as error:
            raise NoGenerable(f"{path}: {english(error)}") from error
        if not 0 < final < math.inf:
            raise NoGenerable(f"{path}: the final time must be positive and finite")
        end = self._parameter("tf", final, {"T": Fraction(1)}, study["tiempoId"], path)
        order = {"tiempo": 0, "campo": 1, "parametro": 2}
        return {"format": FORMAT, "version": 1, "modelId": self.m["id"],
                "mathematical": {"id": f"model-equations-{self.m['id']}", "revision": 1,
                                 "simbolos": sorted(self.simbolos, key=lambda s: order[s["rol"]]), "funciones": [],
                                 "ecuaciones": equations, "condiciones": conditions,
                                 "dominios": [{"id": "it", "variableId": "t", "desde": num(0), "hasta": end}]},
                "values": self.values, "descriptions": self.descriptions, "states": states, "constraints": self.restricciones}


def source_document(model):
    """Common model without equations -> its parameterized equations, values and state identities."""
    return _SourceDocument(model).generar()


def with_source_equations(model):
    """The same model carrying its parameterized equations, as the scaled execution consumes them."""
    motors = {k: v for k, v in model["motores"].items() if k != "adimensionalizacion"}
    document = source_document({**model, "motores": motors})
    data = {**model["datos"], **{f"matematico.{k}": {
        "magnitud": "parametro_matematico", "funcion": "parametro", "declaracion": {"texto": v["valor"], "unidad": v["unidad"]},
        "origen": {"propietarioId": "matematico", "ruta": f"matematico.simbolos.{k}"}} for k, v in document["values"].items()}}
    return leer_modelo_comun({**model, "datos": data, "matematico": document["mathematical"],
                              "restricciones": document["constraints"]})
