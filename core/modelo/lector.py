"""
Strict common-model v0 reader. Returns the original dict when valid; otherwise
raises ErrorModelo with the first problem's path. It neither converts units nor
fills values: missing data is an error, never an implicit default.

The mathematical part uses the nondimensionalization v2 model reader (the same
representation), and that engine's configuration uses its document reader.
Validation rules are not duplicated.
"""

import hashlib
import json
import re

from core.adimensionalizacion import lector as adim

VERSION = 0
LIMITE_BYTES = 8_000_000
CLAVES = ["formato", "version", "id", "nombre", "componentes", "termodinamica", "volumenes", "corrientes",
          "intercambios", "datos", "matematico", "estudio", "motores", "procedencia"]
FUNCIONES_DATO = ["inicial", "frontera", "geometria", "estudio", "parametro"]
FRONTERAS = ["rigida", "presion_prescrita", "sin_relacion", "malla_1d"]
SUPUESTOS_CIERRE = ["fase_no_evaluada", "u_lineal"]
PROCEDENCIAS = ["documento_adimensional", "ensamblaje_v2", "hoja_motor_materia", "nuevo"]
MOTORES = ["adimensionalizacion", "materialDerivation", "energyDerivation", "thermodynamicDerivation", "dynamicDefinition", "momentumDerivation", "hydraulicNetwork", "equationWorkbench", "derivedExecution", "kineticReactions", "equilibriumReactions", "reverseRates"]


class ErrorModelo(Exception):
    def __init__(self, ruta, mensaje):
        super().__init__(f"{ruta}: {mensaje}")
        self.ruta = ruta
        self.mensaje = mensaje


def _fallo(ruta, motivo):
    raise ErrorModelo(ruta, motivo)


def _obj(v, ruta):
    if not isinstance(v, dict):
        _fallo(ruta, "Expected an object")
    return v


def _claves(v, ruta, obligatorias, opcionales=()):
    o = _obj(v, ruta)
    faltan = [k for k in obligatorias if k not in o]
    if faltan:
        _fallo(ruta, "Missing fields: " + ", ".join(faltan))
    sobran = [k for k in o if k not in obligatorias and k not in opcionales]
    if sobran:
        _fallo(ruta, "Unknown fields: " + ", ".join(sobran))
    return o


def _texto(v, ruta):
    if not isinstance(v, str) or not v.strip():
        _fallo(ruta, "Text required")


_IDENTIDAD = re.compile(r"[\w.-]{1,128}")
_CORRIENTE = re.compile(r"[^()\[\]{}]{1,128}")


def _identidad(v, ruta):
    """An identity is an integer (the worksheet and revision-2 documents number their streams) or a plain name.

    The equations name their quantities after it, so it carries no spaces, brackets, quotes or operators.
    """
    if isinstance(v, int) and not isinstance(v, bool):
        return
    _texto(v, ruta)
    if not _IDENTIDAD.fullmatch(v):
        _fallo(ruta, "An identity uses only letters, digits, '_', '-' and '.' (128 characters at most)")


def _identidad_corriente(v, ruta):
    """A stream identity stays free text, as published templates allow, but it cannot contain a call or an index."""
    if isinstance(v, int) and not isinstance(v, bool):
        return
    _texto(v, ruta)
    if not _CORRIENTE.fullmatch(v):
        _fallo(ruta, "A stream identity has no parentheses, brackets or braces (128 characters at most)")


def _lista(v, ruta):
    if not isinstance(v, list):
        _fallo(ruta, "Expected a list")
    return v


def _bool(v, ruta):
    if not isinstance(v, bool):
        _fallo(ruta, "Expected true or false")


def _opcion(v, ruta, opciones):
    if v not in opciones:
        _fallo(ruta, f"Unsupported value ({v!r}); allowed: {', '.join(map(str, opciones))}")


def _numero(v, ruta):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
        _fallo(ruta, "Finite number required")


def _unicos(items, ruta, clave="id", regla=_identidad):
    vistos = set()
    for i, x in enumerate(items):
        k = _obj(x, f"{ruta}[{i}]").get(clave)
        if k is None:
            _fallo(f"{ruta}[{i}].{clave}", "Required")
        if regla:
            regla(k, f"{ruta}[{i}].{clave}")
        elif isinstance(k, bool) or not isinstance(k, (str, int)):
            _fallo(f"{ruta}[{i}].{clave}", "An identity must be text or an integer")
        if k in vistos:
            _fallo(f"{ruta}[{i}].{clave}", f"Duplicate identity: {k!r}")
        vistos.add(k)
    return vistos


def _ref(v, conjunto, ruta, que):
    if not isinstance(v, (str, int, type(None))) or isinstance(v, bool) or v not in conjunto:
        _fallo(ruta, f"Unknown reference ({que} {v!r})")


class _Lectura:
    def __init__(self, m, inspect_initialization=False):
        self.m = m
        self.datos = set(m["datos"])
        self.inspect_initialization = inspect_initialization

    def dato(self, v, ruta, initial=False):
        if initial and self.inspect_initialization:
            _texto(v, ruta)
            return
        _ref(v, self.datos, ruta, "datum")


def leer_modelo_comun(dato):
    return _read_model(dato, inspect_initialization=False)


def leer_modelo_inspeccion(dato):
    """Inspect a draft without inventing missing initial declarations or data.

    The returned document is not admitted for execution. All supplied syntax and
    non-initial references remain strict; the public runnable reader is unchanged.
    """
    return _read_model(dato, inspect_initialization=True)


def _read_model(dato, *, inspect_initialization):
    if len(json.dumps(dato, ensure_ascii=False).encode("utf-8")) > LIMITE_BYTES:
        _fallo("modelo", "The model exceeds 8 MB")
    m = _claves(dato, "modelo", CLAVES, ["restricciones", "observables", "verificaciones", "template", "indexSet", "flowsheet", "flowsheetLayout"])
    _opcion(m["formato"], "formato", ["rage.modelo"])
    _opcion(m["version"], "version", [VERSION])
    _texto(m["id"], "id")
    _texto(m["nombre"], "nombre")
    datos = _obj(m["datos"], "datos")
    for k, d in datos.items():
        r = f"datos.{k}"
        o = _claves(d, r, ["magnitud", "funcion", "declaracion", "origen"])
        _texto(o["magnitud"], r + ".magnitud")
        _opcion(o["funcion"], r + ".funcion", FUNCIONES_DATO)
        dec = _claves(o["declaracion"], r + ".declaracion", ["texto", "unidad"])
        if not isinstance(dec["texto"], str):
            _fallo(r + ".declaracion.texto", "Text required (empty = pending datum)")
        if not isinstance(dec["unidad"], str):
            _fallo(r + ".declaracion.unidad", "Text required (empty for a quantity without a unit)")
        org = _claves(o["origen"], r + ".origen", ["propietarioId", "ruta"])
        _texto(org["propietarioId"], r + ".origen.propietarioId")
        _texto(org["ruta"], r + ".origen.ruta")
    lec = _Lectura(m, inspect_initialization)

    comps = _lista(m["componentes"], "componentes")
    ids_comp = _unicos(comps, "componentes")
    for i, c in enumerate(comps):
        r = f"componentes[{i}]"
        o = _claves(c, r, ["id", "nombre", "simbolo"], ["identidadQuimica", "masaMolar"])
        if isinstance(o["id"], bool) or not isinstance(o["id"], int):
            _fallo(r + ".id", "Integer required")
        _texto(o["nombre"], r + ".nombre")
        _texto(o["simbolo"], r + ".simbolo")
        if "identidadQuimica" in o:
            _claves(o["identidadQuimica"], r + ".identidadQuimica", [], ["cas", "proveedorId"])

    td = _claves(m["termodinamica"], "termodinamica", ["paquetes"])
    paquetes = _lista(td["paquetes"], "termodinamica.paquetes")
    ids_paq = _unicos(paquetes, "termodinamica.paquetes")
    for i, p in enumerate(paquetes):
        r = f"termodinamica.paquetes[{i}]"
        o = _claves(p, r, ["id", "modelo"], ["datosPuros"])
        mod = _claves(o["modelo"], r + ".modelo", ["id", "version"])
        _texto(mod["id"], r + ".modelo.id")
        _texto(mod["version"], r + ".modelo.version")
        if "datosPuros" in o:
            _obj(o["datosPuros"], r + ".datosPuros")

    vols = _lista(m["volumenes"], "volumenes")
    ids_vol = _unicos(vols, "volumenes")
    for i, v in enumerate(vols):
        _leer_volumen(v, f"volumenes[{i}]", ids_comp, ids_paq, lec)

    cors = _lista(m["corrientes"], "corrientes")
    _unicos(cors, "corrientes", regla=_identidad_corriente)
    for i, c in enumerate(cors):
        _leer_corriente(c, f"corrientes[{i}]", ids_comp, ids_vol, lec)

    ints = _lista(m["intercambios"], "intercambios")
    _unicos(ints, "intercambios")
    for i, q in enumerate(ints):
        _leer_intercambio(q, f"intercambios[{i}]", ids_vol, lec)

    if m["matematico"] is not None:
        try:
            adim.leer_modelo(m["matematico"], "matematico", version=2)
        except adim.ErrorContrato as e:
            _fallo(e.ruta, e.mensaje)

    if m["estudio"] is not None:
        _leer_estudio(m["estudio"], lec)

    if "restricciones" in m:
        _leer_restricciones(m)
    for clave, campos in (("observables", ["id", "nombre", "unidadSI", "expresion"]), ("verificaciones", ["id", "descripcion", "expresion", "escala"])):
        if clave in m:
            if m["matematico"] is None:
                _fallo(clave, "Declarations must reference mathematical-model variables")
            xs = _lista(m[clave], clave)
            _unicos(xs, clave, regla=None)
            for i, x in enumerate(xs):
                o = _claves(x, f"{clave}[{i}]", campos, ["tolerancia"])
                _obj(o["expresion"], f"{clave}[{i}].expresion")

    motores = _obj(m["motores"], "motores")
    if "template" in m:
        _read_template(m)
    if "indexSet" in m:
        from .index_sets import read_index_set
        read_index_set(m)
    if "flowsheet" in m:
        from .flowsheet import read_flowsheet
        read_flowsheet(m)
    if "flowsheetLayout" in m:
        from .flowsheet import read_layout
        read_layout(m)
    for nombre, cfg in motores.items():
        _opcion(nombre, f"motores.{nombre}", MOTORES)
    if 'kineticReactions' in motores:
        from .reaction_definition import read_definition
        try:read_definition(motores['kineticReactions'], m)
        except (ValueError, TypeError, KeyError) as error:_fallo('motores.kineticReactions', str(error))
    if 'reverseRates' in motores:
        from core.modelo.reverse_rates import read_definition
        try:read_definition(motores['reverseRates'], m)
        except (ValueError, TypeError, KeyError) as error:_fallo('motores.reverseRates', str(error))
    if 'equilibriumReactions' in motores:
        from .equilibrium_reactions import read_definition
        try:read_definition(motores['equilibriumReactions'],m)
        except (ValueError,TypeError,KeyError,ArithmeticError) as error:_fallo('motores.equilibriumReactions',str(error))
    if "adimensionalizacion" in motores:
        _leer_adim(motores["adimensionalizacion"], m)
    if 'equationWorkbench' in motores:
        from .equation_workbench import read_definition
        try:read_definition(motores['equationWorkbench'])
        except ValueError as error:_fallo('motores.equationWorkbench',str(error))
    if 'derivedExecution' in motores:
        from .derived_execution import read_definition
        try:read_definition(motores['derivedExecution'], m)
        except ValueError as error:_fallo('motores.derivedExecution',str(error))
    if 'hydraulicNetwork' in motores:
        from core.balances.hydraulic_definition import read_definition
        try:read_definition(motores['hydraulicNetwork'],m)
        except ValueError as error:_fallo('motores.hydraulicNetwork',str(error))
    if "dynamicDefinition" in motores:
        from core.modelo.dynamic_definition import read_definition
        try:
            read_definition(motores["dynamicDefinition"], m)
        except ValueError as error:
            _fallo("motores.dynamicDefinition", str(error))
    if "momentumDerivation" in motores:
        from core.balances.momentum_derivation import validate_model_journal
        from core.modelo.operation_journal import JournalError
        try:
            validate_model_journal(m)
        except JournalError as error:
            _fallo("motores.momentumDerivation", str(error))
    if "materialDerivation" in motores:
        from core.balances.material_derivation import MaterialDerivationError, validate_model_journal
        try:
            validate_model_journal(m)
        except MaterialDerivationError as error:
            _fallo("motores.materialDerivation", str(error))

    if "energyDerivation" in motores:
        from core.balances.energy_derivation import validate_model_journal as validate_energy
        from core.modelo.operation_journal import JournalError
        try:
            validate_energy(m)
        except JournalError as error:
            _fallo("motores.energyDerivation", str(error))

    if "thermodynamicDerivation" in motores:
        from core.termodinamica.derivation import validate_model_journal as validate_thermodynamics
        from core.modelo.operation_journal import JournalError
        try:
            validate_thermodynamics(m)
        except JournalError as error:
            _fallo("motores.thermodynamicDerivation", str(error))

    proc = _obj(m["procedencia"], "procedencia")
    _opcion(proc.get("tipo"), "procedencia.tipo", PROCEDENCIAS)
    return m


def _read_template(m):
    """Connectability metadata only; journals remain the deduction authority."""
    t = _claves(m["template"], "template", ["format", "version", "id", "templateVersion", "equipment", "recipe", "ports"], ["momentumPremise"])
    if t["format"] != "rage.model-template" or type(t["version"]) is not int or t["version"] != 1:
        _fallo("template", "Expected rage.model-template version 1")
    for key in ("id", "templateVersion"):
        _texto(t[key], "template." + key)
    _bool(t["equipment"], "template.equipment")
    recipe = _claves(t["recipe"], "template.recipe", ["journals"])
    journals = _lista(recipe["journals"], "template.recipe.journals")
    allowed = ["materialDerivation", "energyDerivation", "momentumDerivation", "thermodynamicDerivation", "equationWorkbench"]
    if not journals:
        _fallo("template.recipe.journals", "At least one recorded journal is required")
    seen = set()
    for journal in journals:
        _texto(journal, "template.recipe.journals")
        if journal not in allowed or journal not in m["motores"] or journal in seen:
            _fallo("template.recipe.journals", "Expected unique references to existing deduction journals")
        _obj(m["motores"][journal], "motores." + journal)
        seen.add(journal)
    premise = _momentum_premise(m)
    if premise:
        _check_prescribed_flows(m)
    if t["equipment"]:
        required = ["materialDerivation", "energyDerivation"] + ([] if premise else ["momentumDerivation"])
        if any(v["termodinamica"]["tipo"] == "equilibrio" for v in m["volumenes"]):
            required.append("thermodynamicDerivation")
        if any(journal not in journals for journal in required):
            _fallo("template.recipe.journals", "Equipment requires recorded matter, energy and momentum journals, plus thermodynamics for package closures")
        _check_equipment_deduction(m)
    ports = _lista(t["ports"], "template.ports")
    if t["equipment"] and not ports:
        _fallo("template.ports", "Equipment requires at least one port")
    seen, boundaries, shaft_torques = set(), set(), set()
    for i, value in enumerate(ports):
        r = f"template.ports[{i}]"
        p = _claves(value, r, ["id", "volumeId", "direction", "kind", "boundary", "variables"], ["donorPhase", "exteriorState", "shaft"])
        _identidad(p["id"], r + ".id")
        if p["id"] in seen:
            _fallo(r + ".id", "Duplicate port identity")
        seen.add(p["id"])
        _texto(p["volumeId"], r + ".volumeId")
        volume = next((v for v in m["volumenes"] if v["id"] == p["volumeId"]), None)
        if volume is None:
            _fallo(r + ".volumeId", "Unknown volume")
        _opcion(p["direction"], r + ".direction", ["inlet", "outlet"])
        _opcion(p["kind"], r + ".kind", ["material", "heat", "work"])
        b = _claves(p["boundary"], r + ".boundary", ["type", "id"])
        _texto(b["id"], r + ".boundary.id")
        _opcion(b["type"], r + ".boundary.type", ["stream", "exchange", "term", "torque"])
        identity = (b["type"], p["volumeId"] if b["type"] in ("term", "torque") else "", b["id"])
        if identity in boundaries:
            _fallo(r + ".boundary", "Boundary already has a port")
        boundaries.add(identity)
        if "shaft" in p:
            units = _shaft_port(m, p, volume, r, shaft_torques)
        elif p["kind"] == "material":
            stream = next((s for s in m["corrientes"] if s["id"] == b["id"]), None)
            if b["type"] != "stream" or stream is None:
                _fallo(r + ".boundary", "Material port requires an existing stream")
            _check_open_port(stream, p, r)
            if p["direction"] == "inlet":
                if "donorPhase" in p or p.get("exteriorState") != "estadoExterior" or not stream.get("estadoExterior"):
                    _fallo(r, "Inlet requires its stream exterior state and no donor phase")
            else:
                if "exteriorState" in p or "donorPhase" not in p:
                    _fallo(r, "Outlet requires donorPhase (null for a homogeneous donor) and no exterior state")
                extraction = stream.get("extraccion", {}).get(p["volumeId"], {})
                expected = extraction.get("fase") if extraction.get("tipo") == "fase" else None
                if p["donorPhase"] != expected or (p["donorPhase"] is not None and not isinstance(p["donorPhase"], str)):
                    _fallo(r + ".donorPhase", "Donor phase must match the stream extraction")
            base = stream["materia"]["base"]
            units = {"flow": {"masica": "kg/s", "molar": "mol/s", "volumetrica": "m^3/s"}[base], "composition": "1", "temperature": "K", "pressure": "Pa", "specificEnthalpy": "J/mol" if base == "molar" else "J/kg"}
        else:
            if "donorPhase" in p or "exteriorState" in p:
                _fallo(r, "Only material ports declare donor or exterior states")
            if b["type"] == "exchange" and p["kind"] == "heat":
                exchange = next((q for q in m["intercambios"] if q["id"] == b["id"]), None)
                if exchange is None:
                    _fallo(r + ".boundary", "Unknown heat exchange")
                _check_open_port(exchange, p, r)
            elif b["type"] == "term" and b["id"] == ("calor" if p["kind"] == "heat" else "trabajo_viscoso") and b["id"] in volume.get("terminos", {}):
                pass
            elif (b["type"] == "term" and p["kind"] == "heat" and b["id"] == "calor" and volume["balances"].get("energia")
                    and isinstance(volume["supuestos"].get("energia"), dict) and volume["supuestos"]["energia"].get("adiabatico") is False):
                # The port names the retained boundary heat-rate term of the energy balance; its value is the
                # recorded heat law (or datum) of the deduction, never a separate numeric copy.
                pass
            elif b["type"] == "term" and p["kind"] == "work" and b["id"] == "trabajo_viscoso" and retains_boundary_work(volume):
                # Likewise for the retained boundary shear work (shaft work) of the first law.
                pass
            else:
                _fallo(r + ".boundary", "Expected an existing heat or work boundary term")
            units = {"power": "W"}
        variables = _claves(p["variables"], r + ".variables", list(units))
        for key, unit in units.items():
            v = _claves(variables[key], r + ".variables." + key, ["unitSI"])
            if v["unitSI"] != unit:
                _fallo(r + ".variables." + key, "Expected SI unit " + unit)


def retains_boundary_work(volume):
    """The recorded first law keeps the boundary shear-work rate, the surface integral of (tau.v).n (shaft work)."""
    energy = volume["supuestos"].get("energia")
    return (volume["balances"].get("energia") is True and isinstance(energy, dict)
            and energy.get("separarPresion") is True and energy.get("sinTrabajoViscoso") is False)


CONTACT_TORQUES = ("motor_torque", "fluid_torque", "bearing_torque", "other_torque")


def rigid_rotor(m, volume):
    """The recorded momentum journal deduces the rotor equation of this volume (contact torques split, up to the cursor)."""
    entry = (m["motores"].get("momentumDerivation") or {}).get("volumes", {}).get(volume["id"])
    if volume["balances"].get("momento") is not True or not isinstance(entry, dict):
        return False
    split = False
    for operation in entry["operations"][:entry.get("cursor", len(entry["operations"]))]:
        split = operation["changes"].get("contactTorques", split)
    return split is True


def _shaft_port(m, p, volume, r, torques):
    """A work port with the optional key `shaft`: it exchanges speed (1/s) and torque (N m); power is their product.

    Boundary {type: torque, id: <contact torque>} is a contact of a rigid rotor, which owns the rotor equation;
    `shaft.torque` is the datum bound to that contact torque. Boundary {type: term, id: trabajo_viscoso} is a volume
    that receives the speed: `shaft.speed` is the datum of the speed in its recorded torque law. A connection
    replaces the datum.
    """
    b = p["boundary"]
    if p["kind"] != "work" or "donorPhase" in p or "exteriorState" in p:
        _fallo(r + ".shaft", "Only a work port exchanges speed and torque")
    if b["type"] == "torque" and b["id"] in CONTACT_TORQUES and rigid_rotor(m, volume):
        role, unit = "torque", "N*m"
    elif b["type"] == "term" and b["id"] == "trabajo_viscoso" and retains_boundary_work(volume):
        role, unit = "speed", "1/s"
    else:
        _fallo(r + ".boundary", "A shaft port names a contact torque of a recorded rigid rotor or a retained boundary shear-work term")
    shaft = _claves(p["shaft"], r + ".shaft", [role])
    datum = m["datos"].get(shaft[role]) if isinstance(shaft[role], str) else None
    if datum is None or datum["declaracion"]["unidad"] != unit:
        _fallo(r + ".shaft." + role, "Expected a declared datum in " + unit)
    if role == "torque":
        if shaft[role] in torques:
            _fallo(r + ".shaft.torque", "Each contact torque needs its own datum")
        torques.add(shaft[role])
    return {"speed": "1/s", "torque": "N*m"}


MOMENTUM_PREMISES = ("prescribed_flows",)


def _momentum_premise(m):
    """Optional `template.momentumPremise` (finding J-1): equipment whose flows are all set outside it.

    {"kind": "prescribed_flows", "reason": text} records that no volume of the template balances
    momentum because every flow crossing it is prescribed (for example by a pump that is not part of
    the equipment); the prescription itself stays a recorded relation of the deduction. With the
    premise, the momentum family is not required and no volume may balance momentum. Coverage of every
    crossing flow is checked by `_check_prescribed_flows`.
    """
    if "momentumPremise" not in m["template"]:
        return None
    premise = m["template"]["momentumPremise"]   # present means checked: null is rejected, as in the TS reader
    _claves(premise, "template.momentumPremise", ["kind", "reason"])
    _opcion(premise["kind"], "template.momentumPremise.kind", list(MOMENTUM_PREMISES))
    _texto(premise["reason"], "template.momentumPremise.reason")
    if any(v["balances"].get("momento") is True for v in m["volumenes"]):
        _fallo("template.momentumPremise", "A prescribed-flow premise replaces the momentum balance; no volume may balance momentum")
    return premise


def recorded_relations(m):
    """Workbench identities that an active operation declares a relation for or isolates."""
    workbench = m["motores"].get("equationWorkbench")
    workbench = workbench if isinstance(workbench, dict) else {}
    operations, cursor = workbench.get("operations"), workbench.get("cursor")
    active = operations[:cursor] if isinstance(operations, list) and type(cursor) is int and cursor >= 0 else []
    given = set()
    for operation in active:
        if isinstance(operation, dict):
            target = {"declare_relation": "left", "isolate": "symbol"}.get(str(operation.get("kind")))
            if target and isinstance(operation.get(target), str):
                given.add(operation[target].strip())
    return given


def _check_prescribed_flows(m):
    """A prescribed-flow premise covers every stream crossing the template (exactly one exterior endpoint).

    Each component flow q__<stream>__<component>(t) of such a stream is given either by the stream's own
    declared flow data, or by a recorded workbench operation up to the cursor that declares a relation for
    it or isolates it from a recorded row (a return flow that follows from a mass balance). Structural: the
    reader names the quantity by its workbench identity and does not judge the content of the relation.
    """
    given = recorded_relations(m)
    for i, stream in enumerate(m["corrientes"]):
        if (stream["desde"] is None) == (stream["hasta"] is None):
            continue
        matter = stream["materia"]
        if "caudalId" in matter:
            continue
        declared = matter.get("caudalIds", {})
        for component in stream["componenteIds"]:
            if str(component) not in declared and _flow_identity(stream["id"], component) not in given:
                _fallo(f"corrientes[{i}]", f"The prescribed-flow premise does not cover this stream: component {component} has neither "
                                           "declared flow data nor a recorded relation for its flow")


def _flow_identity(stream_id, component):
    return time_quantity_identity('q__' + str(stream_id) + '__' + str(component))


def time_quantity_identity(name):
    # The workbench identity of <name>(t); equals core.mathematics.dimensions.catalog.
    text = f"Function({name!r})(Symbol('t', real=True))"
    return "x" + hashlib.sha256(text.encode()).hexdigest()[:10]


def _check_equipment_deduction(m):
    """Equipment must be deduced: each family active somewhere, and every active volume recorded with operations."""
    families = [("materia", "materialDerivation"), ("energia", "energyDerivation"), ("momento", "momentumDerivation")]
    if _momentum_premise(m):
        families = families[:2]
    for flag, journal in families:
        active = [v for v in m["volumenes"] if v["balances"].get(flag) is True]
        if not active:
            _fallo("template.equipment", f"Equipment requires the {flag} balance active in at least one volume")
        entries = m["motores"][journal].get("volumes")
        entries = entries if isinstance(entries, dict) else {}
        for v in active:
            entry = entries.get(v["id"])
            operations = entry.get("operations") if isinstance(entry, dict) else None
            if not isinstance(operations, list) or not operations:
                _fallo("motores." + journal + ".volumes." + v["id"], f"Equipment volume with an active {flag} balance requires a journal entry with at least one operation")
    thermo = m["motores"].get("thermodynamicDerivation")
    entries = thermo.get("volumes") if isinstance(thermo, dict) else None
    entries = entries if isinstance(entries, dict) else {}
    for v in m["volumenes"]:
        if v["termodinamica"]["tipo"] == "equilibrio" and not isinstance(entries.get(v["id"]), dict):
            _fallo("motores.thermodynamicDerivation.volumes." + v["id"], "Equipment volume with an equilibrium closure requires a thermodynamic journal entry")


def _check_open_port(boundary, port, path):
    expected = (None, port["volumeId"]) if port["direction"] == "inlet" else (port["volumeId"], None)
    if (boundary["desde"], boundary["hasta"]) != expected:
        _fallo(path + ".boundary", "Port direction must match an open boundary of its volume")


def _leer_volumen(v, r, ids_comp, ids_paq, lec):
    o = _claves(v, r, ["id", "componenteIds", "balances", "supuestos", "frontera", "termodinamica"] +
                ([] if lec.inspect_initialization else ["inicial"]),
                ["terminos", "volumenDatoId", "densidadDatoId"] + (["inicial"] if lec.inspect_initialization else []))
    # Data for terms retained by the assumptions (balance engine): "<role>.<componentId>" or an energy term.
    for k, d in _obj(o.get("terminos", {}), r + ".terminos").items():
        rol = k.split(".")[0]
        _opcion(rol, f"{r}.terminos.{k}", ["generacion", "consumo", "resto", "calor", "trabajo_viscoso", "fuerzas", "fuente"])
        lec.dato(d, f"{r}.terminos.{k}")
    if "volumenDatoId" in o:
        lec.dato(o["volumenDatoId"], r + ".volumenDatoId")
    if "densidadDatoId" in o:
        lec.dato(o["densidadDatoId"], r + ".densidadDatoId")
    _texto(o["id"], r + ".id")
    for j, c in enumerate(_lista(o["componenteIds"], r + ".componenteIds")):
        _ref(c, ids_comp, f"{r}.componenteIds[{j}]", "component")
    b = _claves(o["balances"], r + ".balances", ["materia", "energia", "momento"])
    for k in ("materia", "energia", "momento"):
        _bool(b[k], f"{r}.balances.{k}")
    s = _claves(o["supuestos"], r + ".supuestos", ["materia", "energia"])
    _obj(s["materia"], r + ".supuestos.materia")
    if s["energia"] is not None:
        _obj(s["energia"], r + ".supuestos.energia")
    f = _obj(o["frontera"], r + ".frontera")
    _opcion(f.get("tipo"), r + ".frontera.tipo", FRONTERAS)
    if f["tipo"] == "rigida":
        _claves(f, r + ".frontera", ["tipo", "datoId"], ["presionRestriccionId"])
        lec.dato(f["datoId"], r + ".frontera.datoId")
    elif f["tipo"] == "presion_prescrita":
        _claves(f, r + ".frontera", ["tipo", "presionId"])
        lec.dato(f["presionId"], r + ".frontera.presionId")
    else:
        _claves(f, r + ".frontera", ["tipo"])
    ini = _obj(o.get("inicial", {}), r + ".inicial")
    if ini.get("tipo") == "por_datos":
        _claves(ini, r + ".inicial", ["tipo"])
    else:
        _claves(ini, r + ".inicial", [] if lec.inspect_initialization else ["cantidades"],
                ["energia", "cantidades"] if lec.inspect_initialization else ["energia"])
        if "cantidades" in ini:
            cant = _claves(ini["cantidades"], r + ".inicial.cantidades", ["base", "datoIds"])
            _opcion(cant["base"], r + ".inicial.cantidades.base", ["masica", "molar", "volumetrica", "densidad"])
            if t_tipo(o) == "equilibrio" and cant["base"] not in ("masica", "molar"):
                _fallo(r + ".inicial.cantidades.base", "An equilibrium closure declares mass or molar amounts")
            for k, d in _obj(cant["datoIds"], r + ".inicial.cantidades.datoIds").items():
                lec.dato(d, f"{r}.inicial.cantidades.datoIds.{k}", initial=True)
        if "energia" in ini:
            en = _claves(ini["energia"], r + ".inicial.energia", ["tipo", "datoId"])
            _opcion(en["tipo"], r + ".inicial.energia.tipo", ["U", "T"])
            lec.dato(en["datoId"], r + ".inicial.energia.datoId", initial=True)
        elif t_tipo(o) == "equilibrio" and not lec.inspect_initialization:
            _fallo(r + ".inicial", "Missing energia")
    # Thermodynamics is always present: every volume must declare a closure.
    t = o["termodinamica"]
    if not isinstance(t, dict) or "tipo" not in t:
        _fallo(r + ".termodinamica", "Every volume must declare its thermodynamic closure (package equilibrium, "
                                     "or an explicit assumption with its reason)")
    _opcion(t["tipo"], r + ".termodinamica.tipo", ["equilibrio", "supuesto"])
    if t["tipo"] == "equilibrio":
        _claves(t, r + ".termodinamica", ["tipo", "paqueteId", "politica"])
        _ref(t["paqueteId"], ids_paq, r + ".termodinamica.paqueteId", "package")
        pol = _claves(t["politica"], r + ".termodinamica.politica", ["cantidad", "cambioInterno", "evaluacion"],
                      ["tiposPermitidos"])
        _opcion(pol["cantidad"], r + ".termodinamica.politica.cantidad", ["sin_restriccion", "monofasico"])
        _opcion(pol["cambioInterno"], r + ".termodinamica.politica.cambioInterno", ["permitido", "prohibido"])
        _opcion(pol["evaluacion"], r + ".termodinamica.politica.evaluacion", ["equilibrio_estable"])
        if f["tipo"] not in ("rigida", "presion_prescrita"):
            _fallo(r + ".frontera", "An equilibrium closure requires a rigid boundary (UV) or prescribed pressure (PH)")
    else:
        _claves(t, r + ".termodinamica", ["tipo", "supuesto", "motivo"], ["parametros"])
        _opcion(t["supuesto"], r + ".termodinamica.supuesto", SUPUESTOS_CIERRE)
        _texto(t["motivo"], r + ".termodinamica.motivo")
        if "parametros" in t:
            if t["supuesto"] != "u_lineal":
                _fallo(r + ".termodinamica.parametros", "Only u_lineal declares parameters")
            par = _claves(t["parametros"], r + ".termodinamica.parametros", ["cId", "uRefId", "TRefId", "TMinId", "TMaxId"], ["rhoId"])
            for k, d in par.items():
                lec.dato(d, f"{r}.termodinamica.parametros.{k}")


def t_tipo(o):
    t = o.get("termodinamica")
    return t.get("tipo") if isinstance(t, dict) else None


def _extremo(v, ids_vol, ruta):
    if v is not None:
        _ref(v, ids_vol, ruta, "volume")


def _leer_corriente(c, r, ids_comp, ids_vol, lec):
    o = _claves(c, r, ["id", "desde", "hasta", "componenteIds", "mecanismo", "materia"],
                ["estadoExterior", "extraccion", "constante"])
    _identidad_corriente(o["id"], r + ".id")
    _extremo(o["desde"], ids_vol, r + ".desde")
    _extremo(o["hasta"], ids_vol, r + ".hasta")
    if o["desde"] is None and o["hasta"] is None:
        _fallo(r, "A stream requires at least one endpoint in a volume")
    for j, k in enumerate(_lista(o["componenteIds"], r + ".componenteIds")):
        _ref(k, ids_comp, f"{r}.componenteIds[{j}]", "component")
    _opcion(o["mecanismo"], r + ".mecanismo", ["convectivo", "selectivo", None])
    mat = _obj(o["materia"], r + ".materia")
    _opcion(mat.get("modo"), r + ".materia.modo", ["por_componente", "total_desde_donante", "total_y_composicion"])
    if mat["modo"] == "total_y_composicion":
        _claves(mat, r + ".materia", ["modo", "base", "caudalId", "fracciones"])
        lec.dato(mat["caudalId"], r + ".materia.caudalId")
        fr = _obj(mat["fracciones"], r + ".materia.fracciones")
        for k, x in fr.items():
            _ref(int(k) if str(k).lstrip("-").isdigit() else k, ids_comp, f"{r}.materia.fracciones.{k}", "component")
            _numero(x, f"{r}.materia.fracciones.{k}")
        if abs(sum(fr.values()) - 1) > 1e-12 or any(x < 0 for x in fr.values()):
            _fallo(r + ".materia.fracciones", "Fractions must be nonnegative and sum to one")
    elif mat["modo"] == "por_componente":
        _claves(mat, r + ".materia", ["modo", "base", "caudalIds"])
        for k, d in _obj(mat["caudalIds"], r + ".materia.caudalIds").items():
            _ref(int(k) if str(k).lstrip("-").isdigit() else k, ids_comp, f"{r}.materia.caudalIds.{k}", "component")
            lec.dato(d, f"{r}.materia.caudalIds.{k}")
    else:
        _claves(mat, r + ".materia", ["modo", "base", "caudalId"])
        lec.dato(mat["caudalId"], r + ".materia.caudalId")
    _opcion(mat["base"], r + ".materia.base", ["masica", "molar", "volumetrica"])
    if "constante" in o:
        _bool(o["constante"], r + ".constante")
    if "extraccion" in o:
        for k in _obj(o["extraccion"], r + ".extraccion"):
            _ref(k, ids_vol, f"{r}.extraccion.{k}", "volume")
    if "estadoExterior" in o:
        ee = _obj(o["estadoExterior"], r + ".estadoExterior")
        lec.dato(ee.get("temperaturaId"), r + ".estadoExterior.temperaturaId")


def _leer_intercambio(q, r, ids_vol, lec):
    o = _claves(q, r, ["id", "desde", "hasta", "ley"], ["temperaturaFronteraId"])
    _identidad(o["id"], r + ".id")
    _extremo(o["desde"], ids_vol, r + ".desde")
    _extremo(o["hasta"], ids_vol, r + ".hasta")
    ley = _obj(o["ley"], r + ".ley")
    _opcion(ley.get("tipo"), r + ".ley.tipo", ["impuesto", "conductancia"])
    if ley["tipo"] == "impuesto":
        _claves(ley, r + ".ley", ["tipo", "potenciaId"])
        lec.dato(ley["potenciaId"], r + ".ley.potenciaId")
    else:
        _claves(ley, r + ".ley", ["tipo", "conductanciaId"], ["temperaturaExteriorId"])
        lec.dato(ley["conductanciaId"], r + ".ley.conductanciaId")
        if "temperaturaExteriorId" in ley:
            lec.dato(ley["temperaturaExteriorId"], r + ".ley.temperaturaExteriorId")
    if "temperaturaFronteraId" in o:
        lec.dato(o["temperaturaFronteraId"], r + ".temperaturaFronteraId")


def _leer_estudio(e, lec):
    if isinstance(e, dict) and e.get('tipo') == 'steady':
        _claves(e, 'estudio', ['tipo', 'version', 'metodoSolicitado'])
        if type(e['version']) is not int or e['version'] != 1 or e['metodoSolicitado'] != 'damped_newton':
            _fallo('estudio', 'Steady study version 1 requires explicit damped_newton selection.')
        return
    o = _claves(e, "estudio", ["tipo", "tiempoId", "metodoSolicitado", "muestras", "rtol", "atol"],
                ["espacial", "cierreMasico"])
    _opcion(o["tipo"], "estudio.tipo", ["temporal"])
    lec.dato(o["tiempoId"], "estudio.tiempoId")
    if o["metodoSolicitado"] is not None:
        _texto(o["metodoSolicitado"], "estudio.metodoSolicitado")
    if isinstance(o["muestras"], bool) or not isinstance(o["muestras"], int) or o["muestras"] < 2:
        _fallo("estudio.muestras", "Integer greater than or equal to 2")
    _numero(o["rtol"], "estudio.rtol")
    at = _claves(o["atol"], "estudio.atol", ["cantidad"], ["energia"])
    for k, x in at.items():
        _numero(x, f"estudio.atol.{k}")
    if "espacial" in o:
        esp = _claves(o["espacial"], "estudio.espacial", ["celdas", "frontera"])
        if isinstance(esp["celdas"], bool) or not isinstance(esp["celdas"], int):
            _fallo("estudio.espacial.celdas", "Integer required")
        _opcion(esp["frontera"], "estudio.espacial.frontera", ["periodica", "valores", "sin_flujo", ""])
    if "cierreMasico" in o:
        _opcion(o["cierreMasico"], "estudio.cierreMasico", ["densidad", "volumen", ""])


def _leer_restricciones(m):
    """Mathematical-variable domain: stop at the instant a variable would
    leave the domain (depletion)."""
    if m["matematico"] is None:
        _fallo("restricciones", "Constraints must reference mathematical-model variables")
    campos = {s["id"] for s in m["matematico"]["simbolos"] if s["rol"] == "campo"}
    rs = _lista(m["restricciones"], "restricciones")
    vistos = set()
    for i, x in enumerate(rs):
        r = f"restricciones[{i}]"
        if "simboloId" in _obj(x, r):
            o = _claves(x, r, ["simboloId", "tipo"])
            _ref(o["simboloId"], campos, r + ".simboloId", "mathematical-model variable")
            if o["simboloId"] in vistos:
                _fallo(r + ".simboloId", f"Duplicate identity: {o['simboloId']!r}")
            vistos.add(o["simboloId"])
        else:
            # An expression that must remain >= 0 (the validity domain of an assumption).
            o = _claves(x, r, ["expresion", "tipo", "descripcion"])
            _obj(o["expresion"], r + ".expresion")
            _texto(o["descripcion"], r + ".descripcion")
        _opcion(o["tipo"], r + ".tipo", ["no_negativo"])


def _leer_adim(cfg, m):
    o = _claves(cfg, "motores.adimensionalizacion", ["version", "formas", "activaId"], ["exploracion", "execution"])
    if m["matematico"] is None and "execution" not in o:
        _fallo("motores.adimensionalizacion", "Nondimensionalization configuration requires the mathematical model")
    # An execution selection without equations is read again with the equations the balance
    # engine derives from the assumptions (core/balances/source_document.py).
    doc = None if m["matematico"] is None else {"formato": "adimensionalizacion", "version": o["version"], "id": m["id"], "nombre": m["nombre"],
           "modelo": m["matematico"], "formas": o["formas"], "activaId": o["activaId"],
           **({"exploracion": o["exploracion"]} if "exploracion" in o else {})}
    try:
        if doc is not None:
            adim.leer_documento(doc)
    except adim.ErrorContrato as e:
        _fallo("motores.adimensionalizacion." + e.ruta, e.mensaje)
    if "execution" in o:
        path = "motores.adimensionalizacion.execution"
        execution = _claves(o["execution"], path, ["version", "objectives", "freeScales"])
        if type(execution["version"]) is not int or execution["version"] != 1:
            _fallo(path + ".version", "Expected execution version 1.")
        objectives = _lista(execution["objectives"], path + ".objectives")
        for index, term_id in enumerate(objectives):
            _texto(term_id, f"{path}.objectives[{index}]")
        if len(set(objectives)) != len(objectives):
            _fallo(path + ".objectives", "Duplicate normalization terms.")
        for symbol_id, quantity in _obj(execution["freeScales"], path + ".freeScales").items():
            _texto(symbol_id, path + ".freeScales")
            _claves(quantity, path + ".freeScales." + symbol_id, ["value", "unit"])
            _numero(quantity["value"], path + ".freeScales." + symbol_id + ".value")
            if quantity["value"] <= 0:
                _fallo(path + ".freeScales." + symbol_id + ".value", "A scale must be positive.")
            if not isinstance(quantity["unit"], str):
                _fallo(path + ".freeScales." + symbol_id + ".unit", "Expected a unit string.")
