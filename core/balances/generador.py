"""
Motor de balances: de las ecuaciones fundamentales y los supuestos de cada
volumen a las ecuaciones explícitas del modelo común (ARCHITECTURE.md §5,
paso 5.5 adelantado por §9.1).

Entrada: un modelo común cuyos volúmenes declaran su estado como supuesto
(`fase_no_evaluada` o `u_lineal`), sus supuestos de reducción (los indicadores
de la hoja: `supuestos.materia`, `supuestos.energia`), la topología (corrientes
entre volúmenes o con el exterior) y los datos. Salida: el mismo modelo con
`matematico` (el árbol del documento v2) y `restricciones`; lo resuelve la
entrada de ecuaciones escritas del compilador (core/compilador/explicito.py).

Leyes generales, sin ramas por equipo, operación ni sustancia:

  materia, por volumen v y componente i (forma total, masa como estado):
      dm_iv/dt = sum_s B_vs mdot_is  - Phi_iv,resto  + G_iv - C_iv
    - los términos de frontera desaparecen si el volumen elimina el transporte
      (frontera fija, sin convección ni difusión);
    - Phi_resto, si la frontera restante no es impermeable;
    - G y C, si las fuentes no se han eliminado; por volumen (tasa · V) si se
      declararon uniformes, integradas si no;
    - mdot_is: dato por componente (base másica o molar · M_i) o caudal total
      por fracciones.

  energía, por volumen v con u(T) declarada como supuesto (u_lineal):
      U_v = m_v u(T_v),  u(T) = u_ref + c (T - T_ref)
      dU_v/dt = sum_s B_vs [max(q,0) h(donante aguas arriba) + min(q,0) h(v)]
                + Qdot + Wtau + Wb + R  - p dV_v/dt (frontera móvil)
    - h = u(T) + p/rho si la entalpía transporta la energía de flujo, u(T) si
      no (y entonces el trabajo de flujo p/rho va aparte);
    - el donante de cada corriente se elige por el signo del caudal, con
      max/min: ninguna dirección se supone;
    - el dominio de validez del supuesto, T_min <= T <= T_max, se vigila:
      el cálculo se detiene al salir de él.

Las expresiones de los datos usan las variables del Engine: por volumen v y
componente de símbolo S, m_S_v, m_total_v, V_v, rho_S_v, rho_total_v; en los
datos propios de un volumen, también m, m_total, V, rho, rho_total, m_S, rho_S,
T y U; y t. Cada una se define una sola vez como expresión de los estados.
"""

import math
from fractions import Fraction

from core import expresiones_motor as ex
from core import unidades as un
from core.messages import english
from core.modelo import leer_modelo_comun

from .material_derivation import MaterialDerivationError, normalize_formulation
from .volume_substitution import FormError, inventory_rate, state_kind, volumetric_flows


class NoGenerable(Exception):
    """El modelo no se puede llevar a ecuaciones explícitas: el motivo, con su ruta."""


# --- árbol común ---------------------------------------------------------------------------
def num(v):
    return {"tipo": "numero", "valor": float(v)}


def sim(i):
    return {"tipo": "simbolo", "id": i}


def suma(*a):
    a = [x for x in a if not (x["tipo"] == "numero" and x["valor"] == 0)]
    return num(0) if not a else a[0] if len(a) == 1 else {"tipo": "suma", "argumentos": list(a)}


def prod(*a):
    if any(x["tipo"] == "numero" and x["valor"] == 0 for x in a):
        return num(0)
    a = [x for x in a if not (x["tipo"] == "numero" and x["valor"] == 1)]
    return num(1) if not a else a[0] if len(a) == 1 else {"tipo": "producto", "argumentos": list(a)}


def neg(a):
    return prod(num(-1), a)


def div(a, b):
    return {"tipo": "cociente", "numerador": a, "denominador": b}


def fun(nombre, *a):
    return {"tipo": "funcion", "nombre": nombre, "argumentos": list(a)}


def es_cero(e):
    return e["tipo"] == "numero" and e["valor"] == 0


# Names shown in messages; the keys are identifiers of the common model.
SOURCES = {"generacion": "generation", "consumo": "consumption"}
MAGNITUDES = {
    "tiempo": "time", "masa": "mass", "caudal_masico": "mass flow", "caudal_molar": "molar flow",
    "tasa_volumetrica_masica": "mass rate per volume", "volumen": "volume", "temperatura": "temperature",
    "energia": "energy", "potencia": "power", "capacidad_calorifica_especifica": "specific heat capacity",
    "energia_especifica": "specific energy", "caudal_volumetrico": "volumetric flow", "densidad": "density",
    "presion": "pressure", "cantidad": "amount", "adimensional": "dimensionless quantity",
}
DIM = {
    "tiempo": {"T": 1},
    "masa": {"M": 1}, "caudal_masico": {"M": 1, "T": -1}, "caudal_molar": {"N": 1, "T": -1},
    "tasa_volumetrica_masica": {"M": 1, "L": -3, "T": -1}, "volumen": {"L": 3}, "temperatura": {"Theta": 1},
    "energia": {"M": 1, "L": 2, "T": -2}, "potencia": {"M": 1, "L": 2, "T": -3},
    "capacidad_calorifica_especifica": {"L": 2, "T": -2, "Theta": -1}, "energia_especifica": {"L": 2, "T": -2},
    "caudal_volumetrico": {"L": 3, "T": -1}, "densidad": {"M": 1, "L": -3}, "presion": {"M": 1, "L": -1, "T": -2}, "cantidad": {"N": 1}, "adimensional": {},
}


def _tiene_variables(arbol):
    return arbol[0] == "var" or arbol[0] == "op" and any(_tiene_variables(x) for x in arbol[2])


def check_flags(formulation, path):
    """Material assumptions must be well formed; the message names the wrong one."""
    if not isinstance(formulation.get("campo", {}), dict):
        raise NoGenerable(f"{path}.campo: expected an object")
    for key, value in formulation.items():
        parts = [(f".campo.{k}", {"campo": {k: x}}) for k, x in value.items()] if key == "campo" else [(f".{key}", {key: value})]
        for place, part in parts:
            try:
                normalize_formulation(part)
            except MaterialDerivationError as error:
                raise NoGenerable(f"{path}{place}: {error}") from error


class _Generador:
    def __init__(self, modelo, *, initialization=True):
        from core.modelo.lector import leer_modelo_inspeccion
        self.initialization = initialization
        self.m = (leer_modelo_comun if initialization else leer_modelo_inspeccion)(modelo)
        m = self.m
        if m["matematico"] is not None:
            raise NoGenerable("the model already carries its written equations")
        if not m["volumenes"]:
            raise NoGenerable("the model has no volumes")
        for v in m["volumenes"]:
            if v["termodinamica"]["tipo"] != "supuesto":
                raise NoGenerable(f"volume {v['id']}: its state comes from equilibrium; the structural compiler path executes it")
        self.comp = {c["id"]: c for c in m["componentes"]}
        self.vol = {v["id"]: v for v in m["volumenes"]}
        self.simbolos = [{"id": "t", "nombre": "t", "rol": "tiempo", "dimension": {"T": {"n": 1, "d": 1}}, "unidad": None,
                          "constante": False, "dependeDe": [], "signo": "desconocido"}]
        self.ecuaciones, self.condiciones, self.restricciones = [], [], []
        self.observables, self.verificaciones = [], []
        self.exterior_m = {}      # componente -> términos que cruzan la frontera del sistema (corrientes exteriores, fuentes)
        self.exterior_E = []      # ídem para la energía (corrientes exteriores, calor, trabajos, fuentes)
        self.alias_global = {"t": sim("t")}
        self._cache = {}

    # --- datos ---------------------------------------------------------------------------
    def _leer_dato(self, did, magnitud, local, ruta):
        """Declared datum -> (syntax tree, variables, unit, path), with its unit and names checked."""
        ruta = ruta or f"datos.{did}"
        if did not in self.m["datos"]:
            raise NoGenerable(f"{ruta}: unknown datum")
        d = self.m["datos"][did]["declaracion"]
        if not d["texto"].strip():
            raise NoGenerable(f"{ruta}: value not declared yet")
        try:
            u = un.interpretar(d["unidad"])
        except un.ErrorUnidad as e:
            raise NoGenerable(f"{ruta}: {english(e)}") from e
        esperada = {k: Fraction(v) for k, v in DIM[magnitud].items()}
        if u["dimension"] != esperada:
            raise NoGenerable(f"{ruta}: unit {d['unidad']!r} ({un.dimension_texto(u['dimension'])}) is not a unit of {MAGNITUDES[magnitud]} ({un.dimension_texto(esperada)})")
        alias = {**self.alias_global, **(local or {})}
        try:
            arbol = ex.analizar(d["texto"], sorted(alias))
        except ex.ErrorExpresion as e:
            raise NoGenerable(f"{ruta}: {english(e)}") from e
        return arbol, alias, u, ruta

    def valor_constante(self, e):
        """Value of a datum expression that depends on nothing, else None."""
        return e["valor"] if e["tipo"] == "numero" else None

    def dato(self, did, magnitud, local=None, ruta=None):
        """Dato -> árbol en SI, con las variables del Engine sustituidas."""
        arbol, alias, u, ruta = self._leer_dato(did, magnitud, local, ruta)
        e = self._traducir(arbol, alias, ruta)
        e = prod(num(u["factor"]), e) if u["factor"] != 1 else e
        e = suma(e, num(u["desplazamiento"])) if u["desplazamiento"] else e
        if e["tipo"] != "numero" and not _tiene_variables(arbol):
            # A constant stays a number whatever its unit or arithmetic, so constancy checks can read it.
            try:
                value = u["factor"] * ex.evaluar(arbol, {}) + u["desplazamiento"]
            except ex.ErrorExpresion as error:
                raise NoGenerable(f"{ruta}: {english(error)}") from error
            if not math.isfinite(value):
                raise NoGenerable(f"{ruta}: the value is not a finite number")
            return num(value)
        return e

    def constante(self, did, magnitud):
        """Valor numérico de un dato que no depende de nada (o None si depende)."""
        e = self.dato(did, magnitud, {})
        return e["valor"] if e["tipo"] == "numero" else None

    def _traducir(self, a, alias, ruta):
        if a[0] == "num":
            return num(a[1])
        if a[0] == "var":
            return alias[a[1]]
        op, args = a[1], [self._traducir(x, alias, ruta) for x in a[2]]
        if op == "+":
            return suma(*args)
        if op == "-":
            return suma(args[0], neg(args[1]))
        if op == "*":
            return prod(*args)
        if op == "/":
            return div(*args)
        if op == "^":
            return {"tipo": "potencia", "base": args[0], "exponente": args[1]}
        if op == "neg":
            return neg(args[0])
        if op == "sqrt":
            return {"tipo": "potencia", "base": args[0], "exponente": num(0.5)}
        if op in ("sin", "cos", "exp", "log", "abs", "min", "max"):
            return fun(op, *args)
        if op == "step":
            raise NoGenerable(f"{ruta}: step is not available in this calculation, which has no restart at the instant of the jump. "
                              "Write a short ramp instead, for example min(1, max(0, (t - 2)/0.01)) for a jump at t = 2 s")
        raise NoGenerable(f"{ruta}: function {op} has no translation into the common expression tree (its derivative does not exist at zero)")

    # --- símbolos ----------------------------------------------------------------------------
    def campo(self, sid, dim, unidad):
        self.simbolos.append({"id": sid, "nombre": sid, "rol": "campo", "dimension": {k: {"n": v, "d": 1} for k, v in dim.items()},
                              "unidad": unidad, "constante": False, "dependeDe": ["t"], "signo": "desconocido"})
        return sim(sid)

    # --- generación --------------------------------------------------------------------------
    def generar(self):
        m = self.m
        # 1. Estados de materia (masa por componente) y variables del Engine por volumen.
        # `estado` is the retained state of each component; `masa` its mass as an expression
        # of the states, or None when the form has no mass (volume without density, local density).
        self.masa, self.V, self.fm, self.estado, self.forma, self.rho = {}, {}, {}, {}, {}, {}
        for v in m["volumenes"]:
            vid, fm = v["id"], v["supuestos"]["materia"]
            self.fm[vid] = fm
            check_flags(fm, f"volumenes.{vid}.supuestos.materia")
            try:
                self.forma[vid] = state_kind(fm, component_count=len(v["componenteIds"]))
            except FormError as error:
                raise NoGenerable(f"volume {vid}: {error}") from error
            if self.forma[vid] != "mass" or fm.get("cantidadVolumen"):
                self._preparar_sustitucion(v)
            elif v.get("densidadDatoId"):
                raise NoGenerable(f"volume {vid}: the mean density only closes m = rho V; apply that substitution or remove the datum")
            if self.forma[vid] != "mass":
                continue
            for c in v["componenteIds"]:
                s = self.comp[c]["simbolo"]
                self.masa[(vid, c)] = self.estado[(vid, c)] = self.campo(f"m_{s}_{vid}", {"M": 1}, "kg")
                self.alias_global[f"m_{s}_{vid}"] = self.masa[(vid, c)]
            self.alias_global[f"m_total_{vid}"] = suma(*[self.masa[(vid, c)] for c in v["componenteIds"]])
        for v in m["volumenes"]:
            vid = v["id"]
            if self.forma[vid] != "mass":
                continue
            if vid in self.rho:                # m = rho V with the density prescribed
                self.V[vid] = div(self.alias_global[f"m_total_{vid}"], self.rho[vid])
                self.alias_global.update({f"V_{vid}": self.V[vid], f"rho_total_{vid}": self.rho[vid],
                                          f"rho_{self.comp[v['componenteIds'][0]]['simbolo']}_{vid}": self.rho[vid]})
            elif v.get("volumenDatoId"):
                self.V[vid] = self._volumen_dato(v)
                self.alias_global[f"V_{vid}"] = self.V[vid]
                for c in v["componenteIds"]:
                    s = self.comp[c]["simbolo"]
                    self.alias_global[f"rho_{s}_{vid}"] = div(self.masa[(vid, c)], self.V[vid])
                self.alias_global[f"rho_total_{vid}"] = div(self.alias_global[f"m_total_{vid}"], self.V[vid])
        # 2. Energía: estado U y temperatura por volumen con u(T) supuesta.
        self.energia = {}
        for v in m["volumenes"]:
            if v["balances"]["energia"]:
                self._preparar_energia(v)
        # 3. Caudales másicos por corriente y componente (una sola vez cada uno).
        self.caudal = {}
        for s in m["corrientes"]:
            self._caudales(s)
        # 4. Ecuaciones.
        for v in m["volumenes"]:
            self._materia(v)
            if v["balances"]["energia"]:
                self._energia(v)
            elif v["termodinamica"]["supuesto"] == "u_lineal":
                raise NoGenerable(f"volume {v['id']}: u(T) is declared without an active energy balance")
            if v["balances"]["momento"]:
                raise NoGenerable(f"volume {v['id']}: the momentum balance is not generated yet")
        for s in m["corrientes"]:
            if s["mecanismo"] == "convectivo":
                q = [self.caudal[(s["id"], c)] for c in s["componenteIds"]]
                for i in range(len(q)):
                    for j in range(i + 1, len(q)):
                        self.restricciones.append({"expresion": prod(q[i], q[j]), "tipo": "no_negativo",
                                                   "descripcion": f"stream {s['id']}: a convective stream carries all its components in the same direction"})
        return self._modelo()

    def _volumen_dato(self, v):
        """Prescribed control volume: positive, checked now if constant and watched if it depends on time."""
        V = self.dato(v["volumenDatoId"], "volumen", {})
        fixed = self.valor_constante(V)
        if fixed is not None and not fixed > 0:
            raise NoGenerable(f"datos.{v['volumenDatoId']}: the control volume must be positive")
        if fixed is None and self.fm[v["id"]].get("cantidadVolumen"):
            if self.fm[v["id"]].get("fija"):
                raise NoGenerable(f"datos.{v['volumenDatoId']}: the boundary is fixed, but the volume depends on time")
            self.restricciones.append({"expresion": V, "tipo": "no_negativo",
                                       "descripcion": f"volume {v['id']}: the prescribed volume must stay positive"})
        return V

    def _preparar_sustitucion(self, v):
        """States and variables of the density-volume and uniform local density forms."""
        vid, forma = v["id"], self.forma[v["id"]]
        if v["balances"]["energia"]:
            raise NoGenerable(f"volume {vid}: keep mass as the state to couple the energy balance")
        if not v["balances"]["materia"]:
            raise NoGenerable(f"volume {vid}: the density-volume form needs an active matter balance")
        if v.get("densidadDatoId"):
            if v.get("volumenDatoId"):
                raise NoGenerable(f"volume {vid}: declare the mean density or the volume, not both; m = rho V closes the other one")
            rho = self.dato(v["densidadDatoId"], "densidad", {})
            fixed = self.valor_constante(rho)
            if fixed is not None and not fixed > 0:
                raise NoGenerable(f"datos.{v['densidadDatoId']}: the mean density must be positive")
            if fixed is None:
                if self.fm[vid].get("densidadMediaConstante"):
                    raise NoGenerable(f"datos.{v['densidadDatoId']}: the assumptions declare a constant mean density, but the datum depends on time")
                self.restricciones.append({"expresion": rho, "tipo": "no_negativo",
                                           "descripcion": f"volume {vid}: the mean density must stay positive"})
            self.rho[vid] = rho
        if forma == "mass":
            if not v.get("volumenDatoId") and vid not in self.rho:
                raise NoGenerable(f"volume {vid}: m = rho V needs the volume or the mean density as a datum")
            if self.fm[vid].get("fija") and vid in self.rho:
                raise NoGenerable(f"volume {vid}: with a fixed boundary the datum is the volume, not the mean density")
            return
        if v.get("volumenDatoId"):
            raise NoGenerable(f"volume {vid}: this form does not take the volume as a datum")
        if forma == "volume":
            c = v["componenteIds"][0]
            V = self.campo(f"V_{vid}", {"L": 3}, "m^3")
            self.estado[(vid, c)], self.V[vid] = V, V
            self.alias_global[f"V_{vid}"] = V
            if vid in self.rho:
                self.masa[(vid, c)] = prod(self.rho[vid], V)
                s = self.comp[c]["simbolo"]
                self.alias_global.update({f"m_{s}_{vid}": self.masa[(vid, c)], f"m_total_{vid}": self.masa[(vid, c)],
                                          f"rho_{s}_{vid}": self.rho[vid], f"rho_total_{vid}": self.rho[vid]})
            return
        if vid in self.rho:
            raise NoGenerable(f"volume {vid}: the local density is the state and cannot also be a datum")
        if any(vid in (s["desde"], s["hasta"]) for s in self.m["corrientes"]):
            raise NoGenerable(f"volume {vid}: the uniform local form has no ports; use the total form to declare streams")
        for c in v["componenteIds"]:
            s = self.comp[c]["simbolo"]
            self.estado[(vid, c)] = self.alias_global[f"rho_{s}_{vid}"] = self.campo(f"rho_{s}_{vid}", {"M": 1, "L": -3}, "kg/m^3")
        self.alias_global[f"rho_total_{vid}"] = suma(*[self.estado[(vid, c)] for c in v["componenteIds"]])

    def _local(self, v, c=None):
        """Variables propias de los datos de un volumen (y de un componente)."""
        vid = v["id"]
        if self.forma[vid] == "density":
            return {"rho_total": self.alias_global[f"rho_total_{vid}"],
                    **{f"rho_{self.comp[k]['simbolo']}": self.estado[(vid, k)] for k in v["componenteIds"]},
                    **({"rho": self.estado[(vid, c)]} if c is not None else {})}
        if vid in self.rho or self.forma[vid] == "volume":
            only = v["componenteIds"][0]
            loc = {"V": self.V[vid]}
            if vid in self.rho:
                s = self.comp[only]["simbolo"]
                loc.update({key: self.masa[(vid, only)] for key in ("m", "m_total", f"m_{s}")})
                loc.update({key: self.rho[vid] for key in ("rho", "rho_total", f"rho_{s}")})
            return loc
        loc = {"m_total": self.alias_global[f"m_total_{vid}"]}
        for k in v["componenteIds"]:
            loc[f"m_{self.comp[k]['simbolo']}"] = self.masa[(vid, k)]
        if c is not None:
            loc["m"] = self.masa[(vid, c)]
        elif len(v["componenteIds"]) == 1:
            loc["m"] = loc["m_total"]
        if vid in self.V:
            loc["V"] = self.V[vid]
            loc["rho_total"] = div(loc["m_total"], self.V[vid])
            for k in v["componenteIds"]:
                loc[f"rho_{self.comp[k]['simbolo']}"] = div(self.masa[(vid, k)], self.V[vid])
            if c is not None:
                loc["rho"] = div(self.masa[(vid, c)], self.V[vid])
        if vid in self.energia:
            e = self.energia[vid]
            loc.update({"T": e["T"], "U": e["U"]})
            if e["rho"] is not None:
                loc["rho"] = e["rho"]
                loc["V"] = div(loc["m_total"], e["rho"])
        return loc

    def _caudales(self, s):
        mat, sid = s["materia"], s["id"]
        extremos = [x for x in (s["desde"], s["hasta"]) if x is not None]
        if any(self.forma[x] == "volume" for x in extremos) and mat["base"] != "volumetrica":
            raise NoGenerable(f"stream {sid}: ports of a volume state are declared as volumetric flows")
        for c in s["componenteIds"]:
            # Una corriente con un solo volumen en un extremo admite también sus variables propias.
            local = {**self.alias_global, **self._local(self.vol[extremos[0]], c)} if len(extremos) == 1 else self.alias_global
            ruta = f"corrientes.{sid}.materia"
            if mat["modo"] == "por_componente":
                did = mat["caudalIds"].get(str(c))
                if did is None:
                    # Only assumptions that remove the transport make a flow unnecessary; a zero flow is a datum with value 0.
                    if not all(self._sin_transporte(self.vol[x]) for x in extremos):
                        raise NoGenerable(f"{ruta}.caudalIds.{c}: the flow of this component is missing; declare it, with the value 0 if nothing flows")
                    q = num(0)
                elif mat["base"] == "masica":
                    q = self.dato(did, "caudal_masico", local, f"{ruta}.caudalIds.{c}")
                    if s.get("constante") is True and self.valor_constante(q) is None and any(self.fm[x].get("cantidadVolumen") for x in extremos):
                        raise NoGenerable(f"{ruta}.caudalIds.{c}: the port is declared constant, but its flow depends on other quantities")
                elif mat["base"] == "molar":
                    q = prod(num(self._M(c, sid)), self.dato(did, "caudal_molar", local, f"{ruta}.caudalIds.{c}"))
                elif len(extremos) == 1 and self.forma[extremos[0]] == "volume":
                    q = self.dato(did, "caudal_volumetrico", local, f"{ruta}.caudalIds.{c}")
                    if s.get("constante") is True and self.valor_constante(q) is None:
                        raise NoGenerable(f"{ruta}.caudalIds.{c}: the port is declared constant, but its flow depends on other quantities")
                else:
                    raise NoGenerable(f"stream {sid}: a volumetric flow needs a control volume with constant mean density shared by its "
                                      "convective ports, and the exterior at the other end")
            elif mat["modo"] == "total_y_composicion":
                x = float(mat["fracciones"][str(c)])
                tot = self.dato(mat["caudalId"], "caudal_masico" if mat["base"] == "masica" else "caudal_molar", local, f"{ruta}.caudalId")
                q = prod(num(x * (1.0 if mat["base"] == "masica" else self._M(c, sid))), tot)
            else:
                raise NoGenerable(f"stream {sid}: mode {mat['modo']} needs the donor state (structural path)")
            self.caudal[(sid, c)] = q

    def _sin_transporte(self, v):
        """The assumptions leave no transport of matter through the boundary."""
        fm = self.fm[v["id"]]
        campo = fm.get("campo", {})
        return bool(fm.get("fija") and campo.get("sinConveccion") and (campo.get("sinDifusion") or len(v["componenteIds"]) == 1))

    def _M(self, c, sid):
        M = self.comp[c].get("masaMolar")
        if not M:
            raise NoGenerable(f"stream {sid}: the molar flow of component {c} has no declared molar mass")
        q = M.get("cantidad", M) if isinstance(M, dict) else {"valor": M, "unidad": "kg/mol"}
        return un.a_SI(float(q["valor"]), q["unidad"])

    def _materia(self, v):
        vid, fm = v["id"], self.fm[v["id"]]
        campo = fm.get("campo", {})
        sin_transporte = self._sin_transporte(v)
        fuentes = {"generacion": not (campo.get("sinReaccion") or campo.get("sinGeneracion")),
                   "consumo": not (campo.get("sinReaccion") or campo.get("sinConsumo"))}
        local = self.forma[vid] == "density"
        uniforme = {"generacion": fm.get("generacionUniforme") or local, "consumo": fm.get("consumoUniforme") or local}
        terminos = v.get("terminos", {})
        acumula = not (fm.get("sinAcumulacion"))
        materia = v["balances"]["materia"]
        from .material_equations import equation_graph
        import sympy as sp
        graph,final,bindings=equation_graph(self.m,vid,fm)
        for c in v["componenteIds"]:
            der = []
            for s in self.m["corrientes"]:
                B = (1 if s["hasta"] == vid else 0) - (1 if s["desde"] == vid else 0)
                if B == 0 or c not in s["componenteIds"]:
                    continue
                q = self.caudal[(s["id"], c)]
                if not materia and not es_cero(q):
                    raise NoGenerable(f"volume {vid}: without a matter balance the amount is constant, but stream {s['id']} changes it; activate matter")
                if sin_transporte:
                    if not es_cero(q):
                        raise NoGenerable(f"volume {vid}: its assumptions remove transport through the boundary, but stream {s['id']} crosses it")
                    continue
                der.append(q if B > 0 else neg(q))
                if s["desde"] is None or s["hasta"] is None:
                    self.exterior_m.setdefault(c, []).append(der[-1])
            if not local and not sin_transporte and not fm.get("restoImpermeable"):
                der.append(neg(self._termino(v, f"resto.{c}", "caudal_masico", c)))
                self.exterior_m.setdefault(c, []).append(der[-1])
            for rol, signo in (("generacion", 1), ("consumo", -1)):
                if not fuentes[rol]:
                    continue
                if local:
                    g = self._termino(v, f"{rol}.{c}", "tasa_volumetrica_masica", c)
                elif uniforme[rol]:
                    if vid not in self.V:
                        raise NoGenerable(f"volume {vid}: a uniform source per volume needs the domain volume as a datum")
                    g = prod(self._termino(v, f"{rol}.{c}", "tasa_volumetrica_masica", c), self.V[vid])
                else:
                    g = self._termino(v, f"{rol}.{c}", "caudal_masico", c)
                der.append(g if signo > 0 else neg(g))
                self.exterior_m.setdefault(c, []).append(der[-1])
                self.restricciones.append({"expresion": self._termino(v, f"{rol}.{c}", "tasa_volumetrica_masica" if uniforme[rol] else "caudal_masico", c),
                                           "tipo": "no_negativo", "descripcion": f"volume {vid}: {SOURCES[rol]} is a nonnegative gross rate"})
            if not materia:
                der = []                       # sin balance de materia: la cantidad declarada es constante
                self.exterior_m.pop(c, None)
            if not acumula:
                raise NoGenerable(f"volume {vid}: without accumulation the balance is algebraic (steady), which this path does not solve yet")
            u = self.estado[(vid, c)]["id"]
            if self.forma[vid] != "mass" or fm.get("cantidadVolumen"):
                der = [self._tasa_sustituida(v, c, graph, final, bindings, uniforme)]
            elif materia:
                # Lower the actual derived law, rather than rebuilding a
                # finished conservation equation independently from flags.
                node=graph.nodes[next(i for i in final if graph.nodes[i].kind=='balance' and not graph.nodes[i].dependent and i.startswith(f'matter.{vid}.{c}.'))].equation
                inventory=next(s for s,b in bindings.items() if b==('inventory',vid,c))
                rate=sp.Derivative(inventory,sp.Symbol('t',real=True))
                solution=sp.solve(node,rate)
                if len(solution)!=1:raise NoGenerable(f'volume {vid}: the derived material law does not determine one inventory rate')
                def lower(expression):
                    binding=bindings.get(expression)
                    if binding:
                        role,owner,component=binding
                        if role=='stream':return self.caudal[(owner,component)]
                        if role=='inventory':return self.masa[(owner,component)]
                        if role=='volume':return self.V[owner]
                        if role in ('generation_density','consumption_density'):
                            source_role='generacion' if role=='generation_density' else 'consumo'
                            return self._termino(v,f'{source_role}.{component}','tasa_volumetrica_masica',component)
                        role={'generation':'generacion','consumption':'consumo','remainder':'resto'}.get(role)
                        if role:
                            uniform=role!='resto' and uniforme[role]
                            value=self._termino(v,f'{role}.{component}','tasa_volumetrica_masica' if uniform else 'caudal_masico',component)
                            return prod(value,self.V[vid]) if uniform else value
                    if expression.is_Number:return num(float(expression))
                    if expression.is_Add:return suma(*(lower(a) for a in expression.args))
                    if expression.is_Mul:return prod(*(lower(a) for a in expression.args))
                    if expression.is_Pow:return {'tipo':'potencia','base':lower(expression.base),'exponente':lower(expression.exp)}
                    raise NoGenerable(f'volume {vid}: an operation in the material graph has no numerical lowering yet')
                der=[lower(solution[0])]
            self.ecuaciones.append({"id": f"materia.{vid}.{c}", "izquierda": {"tipo": "derivada", "expresion": sim(u), "respecto": "t", "orden": 1},
                                    "derecha": suma(*der)})
            if self.initialization:
                ini = v["inicial"]
                if ini.get("tipo") == "por_datos" or "cantidades" not in ini:
                    raise NoGenerable(f"volume {vid}: the initial amounts are missing")
                cant = ini["cantidades"]
                did = cant["datoIds"].get(str(c))
                if did is None:
                    raise NoGenerable(f"volume {vid}: the initial amount of component {c} is missing")
                bases = {"volume": ("volumetrica",), "density": ("densidad",)}.get(self.forma[vid], ("masica", "molar"))
                if cant["base"] not in bases:
                    raise NoGenerable(f"volume {vid}: the initial basis {cant['base']} does not match the retained state ({', '.join(bases)})")
                if cant["base"] in ("volumetrica", "densidad"):
                    m0 = self.dato(did, "volumen" if cant["base"] == "volumetrica" else "densidad", {})
                else:
                    m0 = self.dato(did, "masa", {}) if cant["base"] == "masica" else prod(num(self._M(c, vid)), self.dato(did, "cantidad", {}))
                self.condiciones.append({"id": f"inicial.{u}", "tipo": "inicial", "dominioId": "it",
                                         "ecuacion": {"id": f"inicial.{u}.eq", "izquierda": sim(u), "derecha": m0}})
            self.restricciones.append({"simboloId": u, "tipo": "no_negativo"})

    def _tasa_sustituida(self, v, c, graph, final, bindings, uniforme):
        """Lower the derived law of a density-volume or uniform local form."""
        vid, forma = v["id"], self.forma[v["id"]]
        try:
            rate, extra = inventory_rate(graph, final, bindings, vid, c, forma, volume_given=vid not in self.rho)
        except FormError as error:
            raise NoGenerable(f"volume {vid}: {error}") from error
        flows = volumetric_flows(rate, bindings, c)
        roles = {"generation": "generacion", "consumption": "consumo", "remainder": "resto",
                 "generation_density": "generacion", "consumption_density": "consumo"}

        def lower(expression):
            if expression in flows:
                return self.caudal[(flows[expression], c)]
            role = extra.get(expression) or (bindings[expression][0] if expression in bindings else None)
            if role == "state":
                return self.estado[(vid, c)]
            if role == "inventory":
                return self.masa[(vid, c)]
            if role == "volume":
                return self.V[vid]
            if role == "mean_density":
                if vid not in self.rho:
                    raise NoGenerable(f"volume {vid}: its sources or its remaining boundary need the mean density as a datum")
                return self.rho[vid]
            if role == "stream":
                return self.caudal[(bindings[expression][1], c)]
            if role in roles:
                per_volume = role.endswith("_density")
                return self._termino(v, f"{roles[role]}.{c}", "tasa_volumetrica_masica" if per_volume else "caudal_masico", c)
            if expression.is_Number:
                return num(float(expression))
            if expression.is_Add:
                return suma(*(lower(a) for a in expression.args))
            if expression.is_Mul:
                return prod(*(lower(a) for a in expression.args))
            if expression.is_Pow:
                return div(num(1), lower(expression.base)) if expression.exp == -1 else {
                    "tipo": "potencia", "base": lower(expression.base), "exponente": lower(expression.exp)}
            raise NoGenerable(f"volume {vid}: an operation in the material graph has no numerical lowering yet")
        return lower(rate)

    def _termino(self, v, clave, magnitud, c=None):
        did = v.get("terminos", {}).get(clave)
        if did is None:
            raise NoGenerable(f"volume {v['id']}: its assumptions keep the term {clave}, which has no datum")
        k = (v["id"], clave)
        if k not in self._cache:
            self._cache[k] = self.dato(did, magnitud, {**self.alias_global, **self._local(v, c)}, f"volumenes.{v['id']}.terminos.{clave}")
        return self._cache[k]

    # --- energía -------------------------------------------------------------------------------
    def _preparar_energia(self, v):
        vid, fe, t = v["id"], v["supuestos"]["energia"], v["termodinamica"]
        if fe is None:
            raise NoGenerable(f"volume {vid}: the energy balance is active without its formulation")
        if t["supuesto"] != "u_lineal":
            raise NoGenerable(f"volume {vid}: the state is not evaluated; declare u(T) (u_lineal) or a thermodynamic package")
        motivos = []
        if fe.get("forma") != "total":
            motivos.append("the energy balance must be in total form (Gauss, Reynolds and ports)")
        if fe.get("estacionario") or fe.get("sinAcumulacionTotal"):
            motivos.append("without accumulation the balance is algebraic (steady)")
        if not fe.get("sinCinetica"):
            motivos.append("kinetic energy has not been declared negligible and u(T) does not contain it")
        if not fe.get("uniforme"):
            motivos.append("U = m u(T) requires a uniform thermal state")
        if not (fe.get("monofasico") and fe.get("sinCambioFase")):
            motivos.append("linear u(T) requires a single phase without phase change")
        if not fe.get("separarPresion"):
            motivos.append("stresses must be split into pressure and viscous stress")
        if motivos:
            raise NoGenerable(f"volume {vid}: " + "; ".join(motivos))
        p = t.get("parametros")
        if not p:
            raise NoGenerable(f"volume {vid}: u(T) lacks its parameters (c, u_ref, T_ref, T_min, T_max)")
        c = self.constante(p["cId"], "capacidad_calorifica_especifica")
        uref = self.constante(p["uRefId"], "energia_especifica")
        Tref = self.constante(p["TRefId"], "temperatura")
        Tmin = self.constante(p["TMinId"], "temperatura")
        Tmax = self.constante(p["TMaxId"], "temperatura")
        if None in (c, uref, Tref, Tmin, Tmax):
            raise NoGenerable(f"volume {vid}: the parameters of u(T) must be constant")
        if not c > 0 or not Tmax > Tmin:
            raise NoGenerable(f"volume {vid}: u(T) needs c > 0 and T_max > T_min")
        rho = self.dato(p["rhoId"], "densidad", {}) if p.get("rhoId") else None
        U = self.campo(f"U_{vid}", {"M": 1, "L": 2, "T": -2}, "J")
        mt = self.alias_global[f"m_total_{vid}"]
        T = suma(num(Tref), div(suma(div(U, mt), num(-uref)), num(c)))
        self.energia[vid] = {"U": U, "T": T, "c": c, "uref": uref, "Tref": Tref, "Tmin": Tmin, "Tmax": Tmax, "rho": rho}
        self.alias_global[f"T_{vid}"] = T
        self.alias_global[f"U_{vid}"] = U

    def _u(self, vid, T):
        e = self.energia[vid]
        return suma(num(e["uref"]), prod(num(e["c"]), suma(T, num(-e["Tref"]))))

    def _energia(self, v):
        vid, fe, fm = v["id"], v["supuestos"]["energia"], self.fm[v["id"]]
        e = self.energia[vid]
        fija = fm.get("fija")
        P = None
        if v["frontera"]["tipo"] == "presion_prescrita":
            P = self.dato(v["frontera"]["presionId"], "presion", {"t": sim("t")})
        entalpia = fe.get("entalpia")
        loc = self._local(v)
        der = []
        for s in self.m["corrientes"]:
            B = (1 if s["hasta"] == vid else 0) - (1 if s["desde"] == vid else 0)
            if B == 0:
                continue
            q = suma(*[self.caudal[(s["id"], c)] for c in s["componenteIds"]])   # másico, sentido desde -> hasta
            if es_cero(q):
                continue
            hacia = q if B > 0 else neg(q)                                         # positivo si entra a v
            otro = s["desde"] if B > 0 else s["hasta"]
            if P is None or e["rho"] is None:
                raise NoGenerable(f"volume {vid}: with streams, flow energy needs a prescribed pressure and a density (p/rho)")
            pv = div(P, e["rho"])
            h = lambda u_: suma(u_, pv) if entalpia else u_                       # noqa: E731
            h_v = h(self._u(vid, e["T"]))
            if otro is None:
                Te = (s.get("estadoExterior") or {}).get("temperaturaId")
                h_e = h(self._u(vid, self.dato(Te, "temperatura", {"t": sim("t")}))) if Te else None
            else:
                if otro not in self.energia:
                    raise NoGenerable(f"stream {s['id']}: its other end ({otro}) has no energy balance")
                ot = self.energia[otro]
                h_e = h(self._u(otro, ot["T"]))
            entra, sale = fun("max", hacia, num(0)), fun("min", hacia, num(0))
            if h_e is None:
                constante = self.valor_constante(hacia)
                if constante is not None and constante > 0:
                    raise NoGenerable(f"corrientes.{s['id']}.estadoExterior: the stream enters {vid}; declare its exterior temperature")
                # Sin estado exterior declarado: la corriente solo puede sacar; si se invierte, el cálculo se detiene.
                self.restricciones.append({"expresion": neg(hacia), "tipo": "no_negativo",
                                           "descripcion": f"stream {s['id']}: it enters {vid} and has no declared exterior state"})
                E_s = prod(hacia, h_v)
                h_don = h_v
            else:
                E_s = suma(prod(entra, h_e), prod(sale, h_v))
                h_don = suma(prod(fun("max", fun("min", prod(hacia, num(1e300)), num(1)), num(0)), h_e),
                             prod(fun("max", fun("min", prod(neg(hacia), num(1e300)), num(1)), num(0)), h_v))
            if not entalpia:
                E_s = suma(E_s, prod(hacia, pv))
            der.append(E_s)
            if otro is None:
                self.exterior_E.append(E_s)
            self.observables += [{"id": f"corriente.{s['id']}.mdot", "nombre": f"Flow · stream {s['id']}", "unidadSI": "kg/s", "expresion": q},
                                 {"id": f"corriente.{s['id']}.h", "nombre": f"Donor enthalpy · stream {s['id']}", "unidadSI": "J/kg", "expresion": h_don},
                                 {"id": f"corriente.{s['id']}.E", "nombre": f"Energy into {vid} · stream {s['id']}", "unidadSI": "W", "expresion": E_s}]
        for clave, activo, nombre in (("calor", not (fe.get("adiabatico") or fe.get("sinConduccionLocal")), "Heat into the volume"),
                                      ("trabajo_viscoso", not fe.get("sinTrabajoViscoso"), "Viscous work on the volume"),
                                      ("fuerzas", not fe.get("sinFuerzasVolumen"), "Body-force work"),
                                      ("fuente", not fe.get("sinFuenteVolumetrica"), "Integrated volumetric source")):
            if activo:
                x = self._termino_e(v, clave, loc)
                der.append(x)
                self.exterior_E.append(x)
                self.observables.append({"id": f"volumen.{vid}.{clave}", "nombre": nombre, "unidadSI": "W", "expresion": x})
        if not fija:
            if P is None or e["rho"] is None:
                raise NoGenerable(f"volume {vid}: the moving boundary needs a prescribed pressure and a density for its work p dV/dt")
            dm = suma(*[self._dmdt(v, c) for c in v["componenteIds"]])
            Wb = prod(P, div(dm, e["rho"]))
            der.append(neg(Wb))
            self.exterior_E.append(neg(Wb))
            self.observables.append({"id": f"volumen.{vid}.trabajo_frontera", "nombre": "Boundary pressure work", "unidadSI": "W", "expresion": Wb})
        self.observables.append({"id": f"volumen.{vid}.T", "nombre": "Temperature", "unidadSI": "K", "expresion": e["T"]})
        self.observables.append({"id": f"volumen.{vid}.dUdt", "nombre": "Energy accumulation", "unidadSI": "W", "expresion": suma(*der)})
        if e["rho"] is not None:
            self.observables.append({"id": f"volumen.{vid}.V", "nombre": "Occupied volume", "unidadSI": "m^3", "expresion": div(self.alias_global[f"m_total_{vid}"], e["rho"])})
        elif vid in self.V:
            self.observables.append({"id": f"volumen.{vid}.V", "nombre": "Geometric volume", "unidadSI": "m^3", "expresion": self.V[vid]})
        Uid = e["U"]["id"]
        self.ecuaciones.append({"id": f"energia.{vid}", "izquierda": {"tipo": "derivada", "expresion": sim(Uid), "respecto": "t", "orden": 1},
                                "derecha": suma(*der)})
        if self.initialization:
            ini = v["inicial"].get("energia")
            if ini is None:
                raise NoGenerable(f"volume {vid}: the initial energy or temperature is missing")
            m0 = suma(*[self._inicial_masa(v, c) for c in v["componenteIds"]])
            U0 = self.dato(ini["datoId"], "energia", {}) if ini["tipo"] == "U" else prod(m0, self._u(vid, self.dato(ini["datoId"], "temperatura", {})))
            self.condiciones.append({"id": f"inicial.{Uid}", "tipo": "inicial", "dominioId": "it",
                                     "ecuacion": {"id": f"inicial.{Uid}.eq", "izquierda": sim(Uid), "derecha": U0}})
        self.restricciones.append({"expresion": suma(e["T"], num(-e["Tmin"])), "tipo": "no_negativo",
                                   "descripcion": f"volume {vid}: T >= T_min, validity domain of the u(T) assumption"})
        self.restricciones.append({"expresion": suma(num(e["Tmax"]), neg(e["T"])), "tipo": "no_negativo",
                                   "descripcion": f"volume {vid}: T <= T_max, validity domain of the u(T) assumption"})

    def _termino_e(self, v, clave, loc):
        did = v.get("terminos", {}).get(clave)
        if did is None:
            raise NoGenerable(f"volume {v['id']}: its assumptions keep the energy term {clave}, which has no datum")
        return self.dato(did, "potencia", {**self.alias_global, **loc}, f"volumenes.{v['id']}.terminos.{clave}")

    def _dmdt(self, v, c):
        u = self.masa[(v["id"], c)]["id"]
        return next(e["derecha"] for e in self.ecuaciones if e["izquierda"]["expresion"]["id"] == u)

    def _inicial_masa(self, v, c):
        u = self.masa[(v["id"], c)]["id"]
        return next(x["ecuacion"]["derecha"] for x in self.condiciones if x["ecuacion"]["izquierda"]["id"] == u)

    def _auxiliares(self):
        """Cierres de presupuesto: cada estado frente a la integral de su propio balance, y el sistema
        completo frente a lo que cruza su frontera (las transferencias internas deben anularse)."""
        estados = [(e["izquierda"]["expresion"]["id"], e["derecha"]) for e in self.ecuaciones]
        unidades = {s["id"]: ({k: d["n"] for k, d in s["dimension"].items()}, s["unidad"]) for s in self.simbolos}
        ini = {x["ecuacion"]["izquierda"]["id"]: x["ecuacion"]["derecha"] for x in self.condiciones}
        for u, f in estados:
            a = self.campo(f"aux_{u}", *unidades[u])
            self._ec(a["id"], f, num(0))
            self.verificaciones.append({"id": f"estado.{u}", "descripcion": f"{u}(t) - {u}(0) - integral of its balance",
                                        "expresion": suma(sim(u), neg(ini[u]), neg(a)), "escala": suma(fun("abs", sim(u)), fun("abs", a)), "tolerancia": 1e-7})
        # A volume or local-density state has its own balance above; only mass states add up across volumes.
        masas = {k: x for k, x in self.masa.items() if self.forma[k[0]] == "mass"}
        for c in sorted({c for (_, c) in masas}):
            ms = [masas[(v["id"], c)] for v in self.m["volumenes"] if (v["id"], c) in masas]
            a = self.campo(f"aux_global_{self.comp[c]['simbolo']}", {"M": 1}, "kg")
            self._ec(a["id"], suma(*self.exterior_m.get(c, [])), num(0))
            self.verificaciones.append({"id": f"global.materia.{c}", "descripcion": f"sum_v m_{c} - sum_v m_{c}(0) - integral of what crosses the system boundary",
                                        "expresion": suma(*ms, *[neg(ini[x["id"]]) for x in ms], neg(a)),
                                        "escala": suma(*[fun("abs", x) for x in ms], fun("abs", a)), "tolerancia": 1e-7})
        if self.energia:
            Us = [e["U"] for e in self.energia.values()]
            a = self.campo("aux_global_E", {"M": 1, "L": 2, "T": -2}, "J")
            self._ec(a["id"], suma(*self.exterior_E), num(0))
            self.verificaciones.append({"id": "global.energia", "descripcion": "sum_v U - sum_v U(0) - integral of what crosses the system boundary",
                                        "expresion": suma(*Us, *[neg(ini[x["id"]]) for x in Us], neg(a)),
                                        "escala": suma(*[fun("abs", x) for x in Us], fun("abs", a)), "tolerancia": 1e-7})

    def _ec(self, u, f, x0):
        self.ecuaciones.append({"id": f"auxiliar.{u}", "izquierda": {"tipo": "derivada", "expresion": sim(u), "respecto": "t", "orden": 1}, "derecha": f})
        self.condiciones.append({"id": f"inicial.{u}", "tipo": "inicial", "dominioId": "it", "ecuacion": {"id": f"inicial.{u}.eq", "izquierda": sim(u), "derecha": x0}})

    def _modelo(self):
        if self.initialization:
            self._auxiliares()
        m = dict(self.m)
        m["matematico"] = {"id": f"{m['id']}.balances", "revision": 1, "simbolos": self.simbolos, "funciones": [],
                           "ecuaciones": self.ecuaciones,
                           "dominios": [{"id": "it", "variableId": "t", "desde": num(0), "hasta": num(1)}],
                           "condiciones": self.condiciones}
        m["restricciones"] = self.restricciones
        m["observables"] = self.observables
        m["verificaciones"] = self.verificaciones
        return m


def generar(modelo):
    """Modelo común con volúmenes de estado supuesto -> el mismo modelo con sus ecuaciones explícitas."""
    return _Generador(modelo).generar()


def inspect_equations(model):
    """Generate the same balance laws without initial constraints or budgets."""
    return _Generador(model, initialization=False).generar()
