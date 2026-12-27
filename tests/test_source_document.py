"""Transform source equations derived by the balance engine and their scaled execution."""
import copy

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
    choice = next(f for f in answer["formulaciones"] if f["objetivosAplicados"])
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


def test_parameters_carry_the_units_of_their_data():
    d = source_document(model(VOLUME, {**FLOWS, "q_out": ("0.1*V+2*exp(-t/3)", "L/s")}, "volumetrica"))
    assert {k: v["unidad"] for k, v in d["values"].items()} == {
        "Qein": "m^3*s^-1", "Qsout": "s^-1", "Qsout2": "s^-1", "Qsout3": "m^3*s^-1", "V0": "m^3", "tf": "s"}
    assert float(d["values"]["Qsout"]["valor"]) == pytest.approx(1e-4)
    assert d["states"] == [{"componentId": 1, "fieldId": "V"}]


@pytest.mark.parametrize("flow,reason", [("step(t-1)", "step"), ("2^t", "exponent"), ("1/0", "division by zero"), ("", "q_in|caudalIds"), ("x", "x")])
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


def test_route():
    from fastapi import HTTPException
    from backend.api_modelo import source_equations
    assert source_equations({"modelo": CASES["volume"][0]()})["format"] == "rage.source-document"
    with pytest.raises(HTTPException) as error:
        source_equations({"modelo": model(VOLUME, {**FLOWS, "q_in": ("", "L/s")}, "volumetrica")})
    assert error.value.status_code == 422
    with pytest.raises(HTTPException):
        source_equations({})
