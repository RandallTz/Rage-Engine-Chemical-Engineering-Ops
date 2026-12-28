"""Transform source equations derived by the balance engine and their scaled execution."""
import copy
import math
import re

import pytest

from core.adimensionalizacion.nucleo import procesar
from core.balances import NoGenerable
from core.balances.source_document import source_document, with_source_equations
from core.compilador import NoSoportado, resolver
from core.compilador.report import compilation_report
from core.modelo import ErrorModelo, leer_modelo_comun

from test_volume_substitution import FLOWS, K, MASS, VOLUME, model, states


def scaled(m, scales):
    """Select the core's base formulation with every scale given."""
    math = source_document(m)["mathematical"]
    variables = [s for s in math["simbolos"] if s["rol"] in ("tiempo", "campo")]
    form = {"id": "forma-1", "nombre": "F", "padreId": None, "modeloRevision": 1, "presentacion": "factorizada", "objetivos": [], "transformaciones": [],
            "escalas": [{"simboloId": s["id"], "transformar": True, "nuevoNombre": s["id"] + "_ad", "dimension": s["dimension"], "valor": {"tipo": "libre"}} for s in variables]}
    document = {"formato": "adimensionalizacion", "version": 2, "id": "d", "nombre": "d", "modelo": math, "formas": [form], "activaId": "forma-1"}
    answer = procesar({"formato": "adimensionalizacion.solicitud", "version": 1, "operacion": "adimensionalizar", "documento": document, "opciones": {"presupuesto": 50}})
    choice = next((f for f in answer["formulaciones"] if f["objetivosAplicados"]), answer["formulaciones"][0])
    symbols = {s["id"]: s["variableId"] for s in choice["simbolos"] if "variableId" in s}
    m = copy.deepcopy(m)
    m["motores"]["adimensionalizacion"] = {"version": 2, "formas": [answer["formaBase"]], "activaId": answer["formaBase"]["id"],
                                           "execution": {"version": 1, "objectives": choice["objetivosAplicados"],
                                                         "freeScales": {k: scales[symbols[k]] for k in choice["libres"]}}}
    return m


CASES = {
    "volume": (lambda: model(VOLUME, {**FLOWS, "q_out": ("0.1*V", "m3/s")}, "volumetrica"), "campo.V_v", "campo.V", "m^3"),
    "prescribed volume": (lambda: model(K, {**MASS, "V": ("2+0.3*t", "m3"), "chi": ("0.2*rho", "kg/(m3*s)")}, volumenDatoId="V", terminos={"consumo.1": "chi"}), "campo.m_A_v", "campo.m", "kg"),
    "prescribed density": (lambda: model(K, {**MASS, "rho": ("10+t", "kg/m3"), "chi": ("1", "kg/(m3*s)")}, densidadDatoId="rho", terminos={"consumo.1": "chi"}), "campo.m_A_v", "campo.m", "kg"),
}


@pytest.mark.parametrize("name", CASES)
def test_scaled_execution_reproduces_the_physical_solution(name):
    build, physical_id, scaled_id, unit = CASES[name]
    m = build()
    selected = scaled(m, {"t": {"value": 3, "unit": "s"}, scaled_id[6:]: {"value": 2, "unit": unit}})
    physical, result = states(resolver(m))[physical_id], states(resolver(selected))[scaled_id]
    assert result == pytest.approx(physical, rel=1e-7)
    report = compilation_report(selected)
    assert (report["formulation"], report["sourceModelId"]) == ("scaled", "model-equations-m")
    # A selection saved with its equations written in the request gives the same trajectory.
    legacy = with_source_equations(selected)
    assert legacy["matematico"] and states(resolver(legacy))[scaled_id] == result


CONSUMED = {"cantidadVolumen": False, "campo": {**K["campo"]}}


def total(data, terms, components=("A",)):
    """m as the state, no streams, total consumption in kg/s."""
    return model(CONSUMED, data, ports=(), components=components, terminos=terms)


STOPS = {
    "gross rate of a mass state": (lambda: total({"i1": ("10", "kg"), "k": ("1-0.5*t", "kg/s")}, {"consumo.1": "k"}), "campo.m_A_v", "campo.m", "kg", 2, 9),
    "gross rate of a volume state": (lambda: model({**VOLUME, **K}, {"i1": ("100", "m3"), "rho": ("2", "kg/m3"), "chi": ("0.5-0.1*t", "kg/(m3*s)")}, "volumetrica",
                                                   ports=(), densidadDatoId="rho", terminos={"consumo.1": "chi"}), "campo.V_v", "campo.V", "m^3", 5, 100 * math.exp(-.625)),
    "prescribed V(t)": (lambda: model(K, {"i1": ("4", "kg"), "V": ("2-0.5*t", "m3"), "chi": ("0.2*rho", "kg/(m3*s)")}, ports=(),
                                      volumenDatoId="V", terminos={"consumo.1": "chi"}), "campo.m_A_v", "campo.m", "kg", 4, 4 * math.exp(-.8)),
    "prescribed rho(t)": (lambda: model({}, {"i1": ("4", "kg"), "rho": ("3-t", "kg/m3")}, ports=(), densidadDatoId="rho"), "campo.m_A_v", "campo.m", "kg", 3, 4),
    "depletion": (lambda: total({"i1": ("10", "kg"), "k": ("2", "kg/s")}, {"consumo.1": "k"}), "campo.m_A_v", "campo.m", "kg", 5, 0),
}


@pytest.mark.parametrize("name", STOPS)
def test_scaled_execution_stops_where_the_physical_one_does(name):
    build, physical_id, scaled_id, unit, end, value = STOPS[name]
    m = build()
    selected = scaled(m, {"t": {"value": 3, "unit": "s"}, scaled_id[6:]: {"value": 2, "unit": unit}})
    for result, field in ((resolver(m), physical_id), (resolver(selected), scaled_id)):
        assert result["estado"] == "parcial"
        assert result["ejes"][0]["valores"][-1] == pytest.approx(end, rel=1e-6)
        assert states(result)[field][-1] == pytest.approx(value, rel=1e-6, abs=1e-6)
        assert float(re.search(r"at t = ([\d.e+-]+)", result["procedencia"]["mensaje"])[1].rstrip(".")) == pytest.approx(end, rel=1e-6)


def test_shared_datum_reads_the_variables_of_each_use():
    m = total({"i1": ("1", "kg"), "i2": ("5", "kg"), "k": ("0.1*m", "kg/s")}, {"consumo.1": "k", "consumo.2": "k"}, ("A", "B"))
    result = states(resolver(with_source_equations(m)))
    assert result["campo.m_A"][-1] == pytest.approx(math.exp(-1), rel=1e-7)
    assert result["campo.m_B"][-1] == pytest.approx(5 * math.exp(-1), rel=1e-7)
    assert sorted(source_document(m)["values"]) == ["k_A", "k_B", "m_A0", "m_B0", "tf"]


def test_shared_datum_with_the_same_meaning_keeps_one_parameter():
    # One flow used as inlet and outlet: the mass does not change.
    m = model({"cantidadVolumen": False}, {"i1": ("4", "kg"), "q_in": ("0.1*m", "kg/s"), "q_out": ("9", "kg/s")})
    m["corrientes"][1]["materia"]["caudalIds"]["1"] = "q_in"
    assert len(source_document(m)["values"]) == 3
    assert states(resolver(with_source_equations(m)))["campo.m"][-1] == pytest.approx(4)


@pytest.mark.parametrize("exponent,power", [("0.35", .35), ("(1/13)", 1 / 13), ("0.01", .01), ("0.04", .04), ("0.5", .5), ("(-1/3)", -1 / 3)])
def test_exponents_keep_exact_dimensions(exponent, power):
    # dV/dt = -k V^p, V^(1-p) = V0^(1-p) - (1-p) k t; any wrong coefficient dimension changes the scaled run.
    m = model(VOLUME, {"i1": ("2", "m3"), "q_in": ("0", "m3/s"), "q_out": (f"0.01*V^{exponent}", "m3/s")}, "volumetrica")
    selected = scaled(m, {"t": {"value": 3, "unit": "s"}, "V": {"value": 7, "unit": "m^3"}})
    exact = (2 ** (1 - power) - (1 - power) * .1) ** (1 / (1 - power))
    assert states(resolver(m))["campo.V_v"][-1] == pytest.approx(exact, rel=1e-7)
    assert states(resolver(selected))["campo.V"][-1] == pytest.approx(exact, rel=1e-7)


def test_parameters_carry_the_units_of_their_data():
    d = source_document(model(VOLUME, {**FLOWS, "q_out": ("0.1*V+2*exp(-t/3)", "L/s")}, "volumetrica"))
    assert {k: v["unidad"] for k, v in d["values"].items()} == {
        "Qein": "m^3*s^-1", "Qsout": "s^-1", "Qsout2": "s^-1", "Qsout3": "m^3*s^-1", "V0": "m^3", "tf": "s"}
    assert float(d["values"]["Qsout"]["valor"]) == pytest.approx(1e-4)
    assert d["states"] == [{"componentId": 1, "fieldId": "V"}]


@pytest.mark.parametrize("flow,reason", [("step(t-1)", "step"), ("2^t", "exponent"), ("1/0", "division by zero"), ("", "q_in|caudalIds"), ("x", "x"),
                                         ("1e308*1e308", "not a finite number"), ("V^1e300", "simpler exponent"), ("V^(1/0)", "division by zero"), ("V/1e-320", "not a finite number"), ("(V", "closing parenthesis")])
def test_untranslatable_data_are_located(flow, reason):
    m = model(VOLUME, {**FLOWS, "q_in": (flow, "L/s")}, "volumetrica")
    with pytest.raises(NoGenerable, match=reason) as error:
        source_document(m)
    assert "corrientes.in" in str(error.value)


def test_coupled_volumes_are_rejected():
    m = model({"cantidadVolumen": False}, MASS)
    other = copy.deepcopy(m["volumenes"][0]); other["id"] = "w"
    m["volumenes"].append(other)
    with pytest.raises(NoGenerable, match="one control volume"):
        source_document(m)


def test_selection_that_no_longer_matches_is_rejected():
    m = scaled(CASES["volume"][0](), {"t": {"value": 3, "unit": "s"}, "V": {"value": 2, "unit": "m^3"}})
    m["motores"]["adimensionalizacion"]["formas"][0]["escalas"][1]["simboloId"] = "m"
    with pytest.raises(NoSoportado, match="does not match the derived equations"):
        resolver(m)


def test_reader_needs_equations_for_an_unselected_configuration():
    m = scaled(CASES["volume"][0](), {"t": {"value": 3, "unit": "s"}, "V": {"value": 2, "unit": "m^3"}})
    leer_modelo_comun(m)
    del m["motores"]["adimensionalizacion"]["execution"]
    with pytest.raises(ErrorModelo, match="requires the mathematical model"):
        leer_modelo_comun(m)


def _set(path, value):
    def change(m):
        *parents, last = path
        for key in parents:
            m = m[key]
        m[last] = value
    return change


MATERIAL = ("volumenes", 0, "supuestos", "materia")


@pytest.mark.parametrize("change,place", [
    (_set(("datos", "tf", "declaracion", "texto"), "1/0"), "datos.tf"),
    (_set(("datos", "tf", "declaracion", "texto"), "1e308*1e308"), "datos.tf"),
    (_set(("datos", "q_in", "declaracion", "texto"), "1e308*1e308"), "corrientes.in"),
    (_set(("datos", "q_in", "declaracion", "texto"), "log(0)*V"), "corrientes.in"),
    (_set(("corrientes", 0, "id"), []), r"corrientes\[0\].id"),
    (_set(("volumenes", 0, "componenteIds"), [[]]), r"volumenes\[0\].componenteIds\[0\]"),
    (_set((*MATERIAL, "campo"), None), "volumenes.v.supuestos.materia.campo"),
    (_set((*MATERIAL, "fija"), "no"), "volumenes.v.supuestos.materia.fija"),
    (_set((*MATERIAL, "campo", "sinDifusion"), 1), "volumenes.v.supuestos.materia.campo.sinDifusion"),
    (_set((*MATERIAL, "invariantes"), None), "volumenes.v.supuestos.materia.invariantes"),
    (_set((*MATERIAL, "coordenadas"), []), "volumenes.v.supuestos.materia.coordenadas"),
])
def test_malformed_requests_are_located(change, place):
    from fastapi import FastAPI
    import asyncio
    import httpx
    from backend.api_modelo import router
    app = FastAPI(); app.include_router(router)
    m = CASES["volume"][0]()

    def post(route):      # httpx transport: the pinned Starlette TestClient does not accept the pinned httpx
        async def send():
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return await client.post("/modelo/" + route, json={"modelo": m})
        return asyncio.run(send())

    assert post("source-document").status_code == 200
    change(m)
    for route in ("source-document", "resolver", "compilation"):
        answer = post(route)
        assert answer.status_code == 422, (route, answer.text)
    assert re.search(place, post("source-document").json()["detail"]["message"])


def test_stream_and_heat_identities_are_text_or_integers():
    """The worksheet and revision-2 documents number their streams; only malformed identities are rejected."""
    from core.modelo.lector import _identidad
    for value in ("in", 1, 0):
        _identidad(value, "corrientes[0].id")
    for value in ("", "  ", True, 1.5, None, [], {}):
        with pytest.raises(ErrorModelo, match="Text required"):
            _identidad(value, "corrientes[0].id")
    m = CASES["volume"][0]()
    m["corrientes"][0]["id"] = 7
    assert source_document(m)["format"] == "rage.source-document"


@pytest.mark.parametrize("collection", ["volumenes", "componentes"])
@pytest.mark.parametrize("name", ["v[0]if(exec('x=1'))else(0)", "Tank 1", "T1:3", "a,b", "v\n", "v" * 129])
def test_an_identity_is_a_plain_name(collection, name):
    """Equations name their quantities after these identities, so an imported one may not carry an expression."""
    m = CASES["volume"][0]()
    m[collection][0]["id"] = name
    with pytest.raises(ErrorModelo, match="An identity uses only letters"):
        leer_modelo_comun(m)


@pytest.mark.parametrize("name,accepted", [("v[0]if(exec('x=1'))else(0)", False), ("f(x)", False), ("a{b}", False), ("s" * 129, False),
                                           ("re\\turn 'a'", True), ("retour \u00e9", True)])
def test_a_stream_identity_is_free_text_without_calls(name, accepted):
    from core.modelo.lector import _identidad_corriente
    if accepted:
        _identidad_corriente(name, "corrientes[0].id")
        return
    m = CASES["volume"][0]()
    m["corrientes"][0]["id"] = name
    with pytest.raises(ErrorModelo, match="no parentheses, brackets or braces"):
        leer_modelo_comun(m)


def test_route():
    from fastapi import HTTPException
    from backend.api_modelo import source_equations
    assert source_equations({"modelo": CASES["volume"][0]()})["format"] == "rage.source-document"
    with pytest.raises(HTTPException) as error:
        source_equations({"modelo": model(VOLUME, {**FLOWS, "q_in": ("", "L/s")}, "volumetrica")})
    assert error.value.status_code == 422
    with pytest.raises(HTTPException):
        source_equations({})
