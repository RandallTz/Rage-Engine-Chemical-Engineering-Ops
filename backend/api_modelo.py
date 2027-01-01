"""Rutas del modelo común (docs/contracts/common-model.md, docs/engine/vertical-slice.md).

  POST /modelo/validar   {modelo} -> lectura estricta, relaciones siempre presentes y variables de la capa
  POST /modelo/resolver  {modelo} -> conjunto de resultados en el formato común (compilador + solvers propios)
  POST /modelo/termodinamica {modelo} | {solicitudV2} -> por volumen: cierre, fases candidatas, modelo de estado y
                         relaciones siempre presentes (panel Termodinámica del Engine; no calcula estados)
"""
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from backend.cancellable import cancellable_post
from core.compilador import NoSoportado, resolver
from core.compilador.report import compilation_report
from core.modelo import ErrorModelo, leer_modelo_comun, relaciones
from core.modelo import desde_ensamblaje_v2
from core.solvers import Detencion
from core.termodinamica import NoSoportado as CapaNoSoportada, variables
from core.termodinamica.descripcion import describir

router = APIRouter(prefix="/modelo", tags=["modelo"])


@cancellable_post(router, '/indexed-execution')
def prepare_indexed_execution(body: Any = Body(...)):
    """Prepare the exact network; steady means zeroing its original rates."""
    from core.compilador.indexed_contract import prepare
    try:
        if (not isinstance(body, dict) or set(body) != {'format', 'version', 'model', 'mode'}
                or body['format'] != 'rage.indexed-execution.request'
                or type(body['version']) is not int or body['version'] != 1):
            raise ValueError('Expected indexed execution request version 1.')
        model = leer_modelo_comun(body['model'])
        if 'indexSet' not in model:
            raise ValueError('An index set is required.')
        return prepare(model, body['mode'])[1]
    except (ErrorModelo, ValueError, KeyError, TypeError, NoSoportado) as error:
        raise HTTPException(422, {'message': str(error), 'diagnostics': _located_diagnostics(error)}) from error


def _indexed_request(body, *, solve):
    from core.compilador.indexed_contract import prepare, resolve, validate_selection
    try:
        if set(body) != {'modelo', 'indexedExecution'}:
            raise ValueError('Expected modelo and indexedExecution only.')
        model = leer_modelo_comun(body['modelo'])
        if 'indexSet' not in model:
            raise ValueError('An index set is required.')
        selected = validate_selection(model, body['indexedExecution'])
        return resolve(model, selected) if solve else prepare(model, selected['mode'])[1]
    except (ErrorModelo, ValueError, KeyError, TypeError, NoSoportado) as error:
        raise HTTPException(422, {'message': str(error), 'diagnostics': _located_diagnostics(error)}) from error


def _flowsheet_failure(error):
    diagnostics = _located_diagnostics(error)
    if not diagnostics and isinstance(error, ErrorModelo):
        diagnostics = [{'code': 'invalid_model', 'path': error.ruta, 'message': error.mensaje}]
    return HTTPException(422, {'message': str(error), 'diagnostics': diagnostics})


FLOWSHEET_GUARD = {'message': 'Flowsheets require flowsheet network lowering; no instance is solved in their place.',
                   'diagnostics': [{'code': 'flowsheet_not_lowered', 'path': 'flowsheet',
                                    'message': 'Use flowsheetExecution with /modelo/compilation or /modelo/resolver.'}]}


@router.post('/flowsheet-expansion')
def flowsheet_expansion(body: Any = Body(...)):
    """Replay every recorded template instance of a flowsheet; nothing is lowered."""
    from core.modelo.flowsheet import expand_flowsheet
    from core.modelo.template_instance import TemplateInstanceError
    try:
        if (not isinstance(body, dict) or set(body) != {'format', 'version', 'model'}
                or body['format'] != 'rage.flowsheet-expansion.request' or type(body['version']) is not int or body['version'] != 1):
            raise ValueError('Expected rage.flowsheet-expansion.request version 1.')
        return expand_flowsheet(body['model'])[0]
    except (ErrorModelo, TemplateInstanceError, ValueError, KeyError, TypeError) as error:
        raise _flowsheet_failure(error) from error


@cancellable_post(router, '/flowsheet-execution')
def prepare_flowsheet_execution(body: Any = Body(...)):
    """Prepare the connected network and return its compilation; steady zeroes the original rates."""
    from core.compilador.flowsheet_network import prepare
    try:
        if (not isinstance(body, dict) or set(body) != {'format', 'version', 'model', 'mode'}
                or body['format'] != 'rage.flowsheet-execution.request' or type(body['version']) is not int or body['version'] != 1
                or body['mode'] not in ('dynamic', 'steady')):
            raise ValueError('Expected rage.flowsheet-execution.request version 1 with mode dynamic or steady.')
        model = leer_modelo_comun(body['model'])
        if 'flowsheet' not in model:
            raise ValueError('A flowsheet is required.')
        return prepare(model, body['mode'])[1]
    except (ErrorModelo, ValueError, KeyError, TypeError, NoSoportado) as error:
        raise _flowsheet_failure(error) from error


def _flowsheet_request(body, *, solve):
    from backend.flowsheet_start import resolve
    from backend.plant_column import drawn_recycles
    from core.compilador.flowsheet_network import prepare, validate_selection
    try:
        if set(body) - {'flowsheetStart'} != {'modelo', 'flowsheetExecution'}:
            raise ValueError('Expected modelo and flowsheetExecution, and flowsheetStart when there is one.')
        model = leer_modelo_comun(body['modelo'])
        if 'flowsheet' not in model:
            raise ValueError('A flowsheet is required.')
        selected = validate_selection(model, body['flowsheetExecution'])
        return resolve(model, selected, body.get('flowsheetStart')) if solve else prepare(model, selected['mode'])[1]
    except (ErrorModelo, ValueError, KeyError, TypeError, NoSoportado) as error:
        failure = _flowsheet_failure(error)
        if solve and body['modelo']['flowsheet'].get('recycles') and _not_converged(error):
            # The vapour that rises in a column is also a recycle of the flowsheet, but nobody drew it.
            ill = _not_converged(error).code == 'nonlinear_ill_conditioned'
            failure.detail['message'] = (('The start is close to a solution, but the equations of this plant are too sensitive for the precision of the calculation: a small rounding would change the '
                                          'result too much. This happens with many stages and a product that comes back. Use fewer stages or a smaller reflux ratio in the column.' if ill else
                                          'The recycle did not converge: no steady state of the connected units was found. Send back a smaller fraction, '
                                          'or change the conditions of the units inside the recycle.' if drawn_recycles(body['modelo']['flowsheet']) else
                                          'The column did not converge: no steady state of its stages and the units connected to it was found. Change a little what is asked '
                                          'of the column, its reflux ratio or the heat duty of the unit before it.') + ' The solver says: ' + failure.detail['message'])
        raise failure from error


def _not_converged(error):
    """The error of the solver when its iteration failed, or None when it was the admission of the model."""
    from core.solvers.nonlinear import NonlinearError
    seen = []
    while error is not None and error not in seen:
        if isinstance(error, NonlinearError):
            return error
        seen.append(error)
        error = error.__cause__
    return None


def _spatial_request(body, *, solve):
    """Transform preview or solution of a published spatial model (core/spatial)."""
    from core.resultados import ErrorResultados
    from core.spatial import prepare, resolve
    from core.unidades import ErrorUnidad
    try:
        return resolve(body) if solve else prepare(body)
    except (ErrorModelo, ErrorResultados, ErrorUnidad, ValueError, KeyError, TypeError, NotImplementedError) as error:
        raise _flowsheet_failure(error) from error


def _is_flowsheet(body, key):
    return isinstance(body, dict) and isinstance(body.get(key), dict) and 'flowsheet' in body[key]


@router.post('/chart-data')
def result_chart_data(body: Any = Body(...)):
    from core.modelo.result_charts import chart_data
    from core.resultados import ErrorResultados
    from core.unidades import ErrorUnidad
    try:
        return chart_data(body)
    except (ValueError, TypeError, KeyError, ErrorResultados, ErrorUnidad) as error:
        raise HTTPException(422, {'message': str(error)}) from error


@router.post('/index-set-assessment')
def index_set_assessment(body: Any = Body(...)):
    if not isinstance(body, dict) or body.get('format') != 'rage.index-set-expansion' or type(body.get('version')) is not int or body['version'] != 1:
        raise HTTPException(422, {'message': 'Expected rage.index-set-expansion version 1.'})
    raise HTTPException(422, {'message': 'Indexed stage networks require network lowering.', 'diagnostics': [{'code': 'index_set_not_lowered', 'path': 'indexSet', 'message': 'Numerical execution of the expanded network is not implemented.'}]})


@router.post('/index-set-expansion')
def index_set_expansion(body: Any = Body(...)):
    from core.modelo.index_sets import expand_index_set
    from core.modelo.template_instance import TemplateInstanceError
    try:
        if not isinstance(body, dict) or set(body) != {'format', 'version', 'model'} or body['format'] != 'rage.index-set-expansion.request' or type(body['version']) is not int or body['version'] != 1:
            raise ValueError('Expected rage.index-set-expansion.request version 1.')
        return expand_index_set(body['model'])
    except (ErrorModelo, TemplateInstanceError, ValueError, KeyError, TypeError) as error:
        raise HTTPException(422, {'message': str(error), 'diagnostics': getattr(error, 'diagnostics', [])}) from error


@router.post('/template-instance')
def template_instance(body: Any = Body(...)):
    """Replay a recipe into a fresh, unconnected instance; never copy a result."""
    from core.modelo.template_instance import instantiate_template, TemplateInstanceError
    try:
        if not isinstance(body, dict) or set(body) != {'format','version','model'} or body['format'] != 'rage.template-instance.request' or type(body['version']) is not int or body['version'] != 1:
            raise TemplateInstanceError('request','Expected rage.template-instance.request version 1.')
        return instantiate_template(body['model'])
    except TemplateInstanceError as error:
        raise HTTPException(422, {'message': str(error), 'diagnostics': error.diagnostics}) from error


@router.post('/steady-transform')
def steady_transform(body: Any = Body(...)):
    """One zero-rate Transform of the current dynamic selection, without solving."""
    from core.modelo.steady_transform import prepare_steady_transform
    try:
        if not isinstance(body, dict) or set(body) != {'format', 'version', 'model'} or body['format'] != 'rage.steady-transform.request' or type(body['version']) is not int or body['version'] != 1:
            raise ValueError('Expected rage.steady-transform.request version 1.')
        if isinstance(body['model'], dict) and 'indexSet' in body['model']:
            raise ValueError('Indexed stage networks require network lowering before a steady Transform.')
        if _is_flowsheet(body, 'model'):
            raise HTTPException(422, FLOWSHEET_GUARD)
        return prepare_steady_transform(body['model'])
    except (ErrorModelo, ValueError, KeyError, TypeError, NoSoportado) as error:
        diagnostics = _located_diagnostics(error)
        if not diagnostics and isinstance(error, ErrorModelo):
            diagnostics = [{'code': 'invalid_model', 'path': error.ruta, 'message': error.mensaje}]
        raise HTTPException(422, {'message': str(error), 'diagnostics': diagnostics}) from error


def _located_diagnostics(error):
    """Preserve physical ownership through compiler exception wrappers."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if hasattr(error, 'diagnostics'):
            return error.diagnostics
        error = error.__cause__
    return []


@router.post('/equation-workbench')
def equation_workbench(body: Any = Body(...)):
    """Author typed equation operations in the canonical Model worksheet."""
    from core.modelo.equation_workbench import describe_for_authoring,edit,fundamental_report
    from core.unidades import ErrorUnidad
    try:
        if isinstance(body,dict) and 'draft' in body and set(body)<= {'draft','action'}:return fundamental_report(body['draft'],body.get('action'))
        if not isinstance(body,dict) or set(body)-{'modelo','solicitudV2','action'} or ('modelo' in body)==('solicitudV2' in body):raise ValueError('Expected one physical model and an optional equation operation.')
        model=leer_modelo_comun(desde_ensamblaje_v2(body['solicitudV2']) if 'solicitudV2' in body else body['modelo'])
        return edit(model,body['action']) if 'action' in body else describe_for_authoring(model)
    except (ErrorUnidad,ErrorModelo,ValueError,KeyError,TypeError,NotImplementedError) as error:
        raise HTTPException(422,{'message':str(error)}) from error


@router.post('/reverse-rate')
def reverse_rate(body: Any = Body(...)):
    """Derive, undo or redo a reverse rate law from the package equilibrium (recorded; Python owns the algebra)."""
    from core.balances.reverse_rate_equations import ReverseRateError
    from core.modelo.reverse_rates import describe, edit
    try:
        if not isinstance(body, dict) or set(body) != {'modelo', 'action'} or not isinstance(body['action'], dict):
            raise ValueError('Expected one model and one reverse-rate action.')
        model = leer_modelo_comun(edit(leer_modelo_comun(body['modelo']), body['action']))
        return {'format': 'rage.reverse-rate-report', 'version': 1, 'modelId': model['id'], 'model': model,
                'derivation': describe(model, body['action']['volumeId'])}
    except (ErrorModelo, ReverseRateError, ValueError, KeyError, TypeError) as error:
        raise HTTPException(422, {'message': str(error), 'diagnostics': _located_diagnostics(error)}) from error


@router.post('/derived-execution-source')
def derived_execution_source(body: Any = Body(...)):
    """Read-only pin for selecting the exact Transform graph in Solve."""
    from core.compilador.derived import source_signature
    try:
        model = leer_modelo_comun(desde_ensamblaje_v2(body['solicitudV2'])) if isinstance(body, dict) and set(body) == {'solicitudV2'} else _modelo(body)
        return {'format': 'rage.derived-execution-source', 'version': 1,
                'modelId': model['id'], 'sourceSignature': source_signature(model)}
    except (ErrorModelo, ValueError, KeyError, TypeError, NotImplementedError) as error:
        raise HTTPException(422, {'message': str(error)}) from error


@router.post('/hydraulics')
def hydraulic_inspection(body: Any = Body(...)):
    """Inspect generic hydraulic bindings, data roles and the admitted compiler."""
    from core.compilador.hydraulics import HydraulicSystem
    try:
        if not isinstance(body,dict) or set(body)!={'modelo'}:raise ValueError('Expected one common model envelope.')
        model=leer_modelo_comun(body['modelo']);system=HydraulicSystem(model)
        return {'format':'rage.hydraulic-inspection','version':1,'modelId':model['id'],'dataFields':list(system.data_fields.values()),'report':system.report()}
    except (ErrorModelo, ValueError, KeyError, TypeError, NoSoportado) as error:
        raise HTTPException(422,{'message':str(error), 'diagnostics':getattr(error,'diagnostics',[])}) from error


@router.post('/hydraulics/admission')
def hydraulic_admission(body: Any = Body(...)):
    """Check the physical reduction without evaluating numerical data in Model."""
    from core.compilador.hydraulics import validate_admission
    try:
        if not isinstance(body, dict) or set(body) != {'modelo'}:
            raise ValueError('Expected one common model envelope.')
        model = leer_modelo_comun(body['modelo'])
        validate_admission(model)
        return {'format': 'rage.model-admission', 'version': 1, 'modelId': model['id'],
                'scope': 'reduced-hydraulics', 'diagnostics': []}
    except (ErrorModelo, ValueError, KeyError, TypeError, NoSoportado) as error:
        raise HTTPException(422, {'message': str(error),
                                 'diagnostics': getattr(error, 'diagnostics', [])}) from error


@router.post("/momentum-derivation")
def momentum_derivation(body: Any = Body(...)):
    """Replay fundamental-law operations; no pump solver or property invention."""
    import copy
    from core.balances.momentum_derivation import FORMAT, describe_volume, edit_journal
    try:
        if not isinstance(body, dict) or set(body) - {"modelo", "solicitudV2", "volumeId", "action"} or ("modelo" in body) == ("solicitudV2" in body):
            raise ValueError("Expected one model envelope, volumeId and an optional action.")
        model = copy.deepcopy(desde_ensamblaje_v2(body["solicitudV2"]) if "solicitudV2" in body else body["modelo"])
        owner = body.get("volumeId")
        physical = copy.deepcopy(model)
        if isinstance(physical, dict) and isinstance(physical.get("motores"), dict):
            physical["motores"].pop("momentumDerivation", None)
        leer_modelo_comun(physical)
        if not isinstance(owner, str) or not any(v["id"] == owner for v in model["volumenes"]):
            raise ValueError("An existing momentum control volume is required.")
        journal = model["motores"].get("momentumDerivation", {"format": FORMAT, "version": 1, "volumes": {}})
        if "action" in body:
            journal = edit_journal(journal, owner, body["action"])
            model["motores"]["momentumDerivation"] = journal
        leer_modelo_comun(model)
        preview = owner not in journal["volumes"]
        if preview:
            journal = copy.deepcopy(journal)
            journal["volumes"][owner] = {"origin": "recorded", "operations": []}
        return {"journal": model["motores"].get("momentumDerivation"), "preview": preview,
                "development": describe_volume(journal, owner, model)}
    except (ErrorModelo, ValueError, KeyError, TypeError) as error:
        raise HTTPException(422, {"message": str(error)}) from error


@router.post("/thermodynamic-derivation")
def thermodynamic_derivation(body: Any = Body(...)):
    """Develop state relations and explicit package choices, independently of balances."""
    from core.termodinamica.derivation import describe_volume, edit_journal
    from core.modelo.operation_journal import JournalError, keys
    try:
        keys(body, ["journal", "volumeId", "fixed"], ["action", "configured"])
        journal = edit_journal(body["journal"], body["volumeId"], body["action"], body.get("configured")) if "action" in body else body["journal"]
        return {"journal": journal, "development": describe_volume(journal, body["volumeId"], body["fixed"])}
    except JournalError as error:
        raise HTTPException(422, {"code": "invalid_thermodynamic_derivation", "message": str(error)}) from error


@router.post("/energy-derivation")
def energy_derivation(body: Any = Body(...)):
    """Develop the first law from recorded operations; never solve a state."""
    from core.balances.energy_derivation import describe_volume, edit_journal
    from core.modelo.operation_journal import JournalError, keys
    try:
        keys(body, ["journal", "volumeId", "context"], ["action"])
        journal = edit_journal(body["journal"], body["volumeId"], body["action"]) if "action" in body else body["journal"]
        return {"journal": journal, "development": describe_volume(journal, body["volumeId"], body["context"])}
    except JournalError as error:
        raise HTTPException(422, {"code": "invalid_energy_derivation", "message": str(error)}) from error


@router.post("/material-derivation")
def material_derivation(body: Any = Body(...)):
    """Replay or author material assumptions; no integration or thermodynamic solve."""
    from core.balances.material_derivation import MaterialDerivationError, describe_volume, edit_journal
    try:
        if not isinstance(body, dict) or set(body) - {"journal", "volumeId", "action"} or not {"journal", "volumeId"} <= set(body):
            raise MaterialDerivationError("Expected journal, volumeId and an optional action.")
        journal = body["journal"]
        if "action" in body:
            journal = edit_journal(journal, body["volumeId"], body["action"])
        return {"journal": journal, "development": describe_volume(journal, body["volumeId"])}
    except MaterialDerivationError as error:
        raise HTTPException(422, {"code": "invalid_material_derivation", "message": str(error)}) from error


def _modelo(cuerpo):
    if not isinstance(cuerpo, dict) or "modelo" not in cuerpo:
        raise HTTPException(422, "se espera {'modelo': <modelo común v0>}")
    try:
        from core.compilador.derived import validate_selected_data, LoweringError
        validate_selected_data(cuerpo["modelo"])
        return leer_modelo_comun(cuerpo["modelo"])
    except LoweringError as error:
        raise HTTPException(422, {"codigo": "no_soportado", "mensaje": str(error), "diagnostics": error.diagnostics}) from error
    except ErrorModelo as e:
        raise HTTPException(422, {"ruta": e.ruta, "mensaje": e.mensaje}) from e


@router.post("/validar")
def validar(cuerpo: Any = Body(...)):
    m = _modelo(cuerpo)
    try:
        var = variables(m)
    except CapaNoSoportada as e:
        var, aviso = [], str(e)
    else:
        aviso = None
    return {"formato": "rage.modelo.validacion", "version": 0, "relaciones": relaciones(m), "variables": var,
            **({"aviso": aviso} if aviso else {})}


def _inverse_steady(body, model):
    """Solve evidence augments the pinned forward selection without changing it."""
    from core.solvers.inverse_steady import InverseSteadySystem
    from core.compilador.steady import read_report
    if not isinstance(body, dict) or set(body) - {'modelo', 'inverseSpecification'}:
        raise HTTPException(422, {'message': 'Expected modelo and inverseSpecification.'})
    system = InverseSteadySystem(model, body['inverseSpecification'])
    read_report(system.report)
    return system


@cancellable_post(router, "/resolver")
def resolver_modelo(cuerpo: Any = Body(...)):
    if isinstance(cuerpo, dict) and 'flowsheetExecution' in cuerpo:
        return _flowsheet_request(cuerpo, solve=True)
    if isinstance(cuerpo, dict) and 'spatialExecution' in cuerpo:
        return _spatial_request(cuerpo, solve=True)
    if _is_flowsheet(cuerpo, 'modelo'):
        raise HTTPException(422, FLOWSHEET_GUARD)
    if isinstance(cuerpo, dict) and 'indexedExecution' in cuerpo:
        return _indexed_request(cuerpo, solve=True)
    if isinstance(cuerpo, dict) and isinstance(cuerpo.get('modelo'), dict) and 'indexSet' in cuerpo['modelo']:
        raise HTTPException(422, {'message': 'Indexed stage networks require network lowering; no generic stage is solved in their place.', 'diagnostics': [{'code': 'index_set_not_lowered', 'path': 'indexSet'}]})
    assessment = None
    if isinstance(cuerpo, dict) and 'assessmentVersion' in cuerpo and 'inverseSpecification' not in cuerpo:
        if type(cuerpo['assessmentVersion']) is not int or cuerpo['assessmentVersion'] != 1:
            raise HTTPException(422, {'message': 'Unsupported assessment version.'})
        assessment = model_assessment({'format': 'rage.model-assessment.request', 'version': 1, 'model': cuerpo.get('modelo')})
    try:
        m = _modelo(cuerpo)
        if isinstance(cuerpo, dict) and 'inverseSpecification' in cuerpo:
            from core.compilador.steady import read_result
            result = read_result(_inverse_steady(cuerpo, m).solve())
        else:
            result = resolver(m)
        if assessment is not None:
            from core.compilador.assessment import attach_result
            return attach_result(assessment, result)
        return result
    except HTTPException as error:
        if assessment is not None:
            detail = error.detail if isinstance(error.detail, dict) else {'mensaje': error.detail}
            raise HTTPException(error.status_code, {**detail, 'assessment': assessment}) from error
        raise
    except Detencion as error:
        # A stop outside the published trajectory is an answer about the model, never a server failure.
        raise HTTPException(422, {'codigo': error.codigo, 'mensaje': error.mensaje, 'diagnostics': [],
                                 **({'assessment': assessment} if assessment is not None else {})}) from error
    except (NoSoportado, CapaNoSoportada) as e:
        raise HTTPException(422, {"codigo": "no_soportado", "mensaje": str(e), "diagnostics": _located_diagnostics(e),
                                 **({'assessment': assessment} if assessment is not None else {})}) from e


def _session_call(call):
    from core.compilador.run_session import SessionError
    try:
        return call()
    except SessionError as error:
        raise HTTPException(error.status, {'code': error.code, 'message': error.message, 'diagnostics': error.diagnostics}) from error


def _session_id(body):
    if not isinstance(body, dict) or not isinstance(body.get('sessionId'), str):
        raise HTTPException(422, {'code': 'invalid_request', 'message': 'Expected a sessionId.'})
    return body['sessionId']


@router.post('/run-session/start')
def run_session_start(body: Any = Body(...)):
    """Demo 0.3 C7: answer at once with a session id; lowering runs in the background and `status` reports it."""
    from core.compilador.run_session import SESSIONS
    if not isinstance(body, dict) or set(body) - {'modelo', 'scheduled'}:
        raise HTTPException(422, {'code': 'invalid_request', 'message': 'Expected modelo and an optional scheduled list.'})
    model = _modelo(body)
    session = _session_call(lambda: SESSIONS.start(model, body.get('scheduled')))
    return {'sessionId': session.id, 'state': session.state}


@router.post('/run-session/status')
def run_session_status(body: Any = Body(...)):
    from core.compilador.run_session import SESSIONS
    return _session_call(lambda: SESSIONS.status(_session_id(body)))


@router.post('/run-session/advance')
def run_session_advance(body: Any = Body(...)):
    """Run to `to`, then apply `actions` at that edge. `seq` makes a retry return the same rows; a zero-length
    advance is the keep-alive of a paused client."""
    from core.compilador.run_session import SESSIONS
    if not isinstance(body, dict) or not {'sessionId', 'seq', 'to'} <= set(body) or set(body) - {'sessionId', 'seq', 'to', 'actions'}             or type(body['seq']) is not int:
        raise HTTPException(422, {'code': 'invalid_request', 'message': 'Expected sessionId, an integer seq, to and optional actions.'})
    return _session_call(lambda: SESSIONS.advance(body['sessionId'], body['seq'], body['to'], body.get('actions')))


@router.post('/run-session/stop')
def run_session_stop(body: Any = Body(...)):
    from core.compilador.run_session import SESSIONS
    return _session_call(lambda: SESSIONS.stop(_session_id(body)))


@router.post('/assessment')
def model_assessment(body: Any = Body(...)):
    """A versioned draft assessment; it does not weaken the executable reader."""
    from core.compilador.assessment import assess_model, read_assessment
    try:
        if (not isinstance(body, dict) or not {'format', 'version', 'model'} <= body.keys() or
                body.keys() - {'format', 'version', 'model', 'initialize'} or body['format'] != 'rage.model-assessment.request' or
                type(body['version']) is not int or body['version'] != 1 or not isinstance(body['model'], dict)):
            raise ValueError('Expected rage.model-assessment.request v1 with one model.')
        if 'indexSet' in body['model']:
            raise HTTPException(422, {'message': 'Indexed stage networks require network lowering.', 'diagnostics': [{'code': 'index_set_not_lowered', 'path': 'indexSet'}]})
        if 'flowsheet' in body['model']:
            raise HTTPException(422, FLOWSHEET_GUARD)
        return read_assessment(assess_model(body['model'], initialize=body.get('initialize', True)))
    except (ValueError, TypeError) as error:
        raise HTTPException(422, {'message': str(error)}) from error


@cancellable_post(router, "/compilation")
def describe_compilation(cuerpo: Any = Body(...)):
    if isinstance(cuerpo, dict) and 'flowsheetExecution' in cuerpo:
        return _flowsheet_request(cuerpo, solve=False)
    if isinstance(cuerpo, dict) and 'spatialExecution' in cuerpo:
        return _spatial_request(cuerpo, solve=False)
    if _is_flowsheet(cuerpo, 'modelo'):
        raise HTTPException(422, FLOWSHEET_GUARD)
    if isinstance(cuerpo, dict) and 'indexedExecution' in cuerpo:
        return _indexed_request(cuerpo, solve=False)
    if isinstance(cuerpo, dict) and set(cuerpo) == {"solicitudV2"}:
        try:
            model = leer_modelo_comun(desde_ensamblaje_v2(cuerpo["solicitudV2"]))
        except (ErrorModelo, KeyError, TypeError, ValueError) as error:
            raise HTTPException(422, {"codigo": "solicitud_invalida", "mensaje": str(error)}) from error
    else:
        model = _modelo(cuerpo)
    if 'indexSet' in model:
        raise HTTPException(422, {'message': 'Indexed stage networks require network lowering.', 'diagnostics': [{'code': 'index_set_not_lowered', 'path': 'indexSet'}]})
    try:
        if isinstance(cuerpo, dict) and 'inverseSpecification' in cuerpo:
            return _inverse_steady(cuerpo, model).report
        return compilation_report(model)
    except (NoSoportado, CapaNoSoportada) as error:
        raise HTTPException(422, {"codigo": "no_soportado", "mensaje": str(error), "diagnostics": _located_diagnostics(error)}) from error


@router.post("/formulation-summary")
def describe_formulation(body: Any = Body(...)):
    """Model -> Transform handoff; independent of study data or state initialization."""
    from core.compilador.presentation import formulation_summary, symbolic_formulation_summary
    try:
        if isinstance(body,dict) and set(body)=={'draft'}:
            return symbolic_formulation_summary(body['draft'])
        model = leer_modelo_comun(desde_ensamblaje_v2(body["solicitudV2"])) if isinstance(body, dict) and set(body) == {"solicitudV2"} else _modelo(body)
        return formulation_summary(model)
    except (ErrorModelo, ValueError, KeyError, TypeError) as error:
        raise HTTPException(422, {"message": str(error)}) from error


@router.post("/source-document")
def source_equations(body: Any = Body(...)):
    """Transform source: the derived balance equations with named, dimensioned parameters."""
    from core.balances import NoGenerable
    from core.balances.source_document import source_document
    if not isinstance(body, dict) or set(body) != {"modelo"}:
        raise HTTPException(422, {"message": "Expected {'modelo': <common model>}."})
    try:
        return source_document(leer_modelo_comun(body["modelo"]))
    except (ErrorModelo, NoGenerable) as error:
        raise HTTPException(422, {"message": str(error)}) from error


@router.post("/dynamic-definition")
def dynamic_definition(body: Any = Body(...)):
    """Physical Model policy authoring; no equilibrium initialization or integration."""
    from core.modelo.dynamic_definition import describe_definition, edit_definition
    import copy
    try:
        if not isinstance(body, dict) or set(body) - {"modelo", "solicitudV2", "action"} or ("modelo" in body) == ("solicitudV2" in body):
            raise ValueError("Expected one model envelope and an optional action.")
        model = copy.deepcopy(desde_ensamblaje_v2(body["solicitudV2"]) if "solicitudV2" in body else body["modelo"])
        if "action" in body:
            # Validate the whole physical definition before authoring. Isolate
            # only this extension so Undo can repair its stale binding.
            physical = copy.deepcopy(model)
            if isinstance(physical, dict) and isinstance(physical.get("motores"), dict):
                physical["motores"].pop("dynamicDefinition", None)
            leer_modelo_comun(physical)
            model["motores"]["dynamicDefinition"] = edit_definition(model, body["action"])
        model = leer_modelo_comun(model)
        return {"definition": model["motores"].get("dynamicDefinition"), "formulation": describe_definition(model)}
    except (ErrorModelo, ValueError, KeyError, TypeError) as error:
        raise HTTPException(422, {"message": str(error)}) from error


@router.post("/termodinamica")
def termodinamica(cuerpo: Any = Body(...)):
    if isinstance(cuerpo, dict) and "solicitudV2" in cuerpo:
        try:
            m = leer_modelo_comun(desde_ensamblaje_v2(cuerpo["solicitudV2"]))
        except (ErrorModelo, KeyError, TypeError, ValueError) as e:
            raise HTTPException(422, {"codigo": "solicitud_invalida", "mensaje": str(e)}) from e
    else:
        m = _modelo(cuerpo)
    return describir(m)


@router.get("/eos-diagrams/capabilities")
def eos_diagram_capabilities():
    """Operations and packages of the elevated-pressure EOS diagrams (peng-robinson-vdw1f, psrk-unifac)."""
    from backend.eos_diagrams import capabilities
    return capabilities()


@router.post("/eos-diagrams")
def eos_diagram(body: Any = Body(...)):
    """Bubble/dew curve, isotherm or critical locus of an EOS package; every rejection is a response, not a 422."""
    from backend.eos_diagrams import compute
    return compute(body)


@router.get("/sle-diagrams/capabilities")
def sle_diagram_capabilities():
    """Liquid models, registered solids and limits of the binary solid-liquid diagrams."""
    from backend.sle_diagrams import capabilities
    return capabilities()


@router.post("/sle-diagrams")
def sle_diagram(body: Any = Body(...)):
    """Both liquidus branches and the simple eutectic of a binary; every rejection of a parsed body is a response."""
    from backend.sle_diagrams import compute
    return compute(body)


@router.get("/lv-branches/capabilities")
def lv_branch_capabilities():
    """Operations, packages and budget of the liquid-vapour branches by arc length."""
    from backend.lv_branch_diagrams import capabilities
    return capabilities()


@router.post("/lv-branches")
def lv_branches(body: Any = Body(...)):
    """Binary T-xy/P-xy branch or (T, P) envelope by arc length; every rejection is a response, not a 422."""
    from backend.lv_branch_diagrams import compute
    return compute(body)


@router.get("/published-templates")
def published_templates():
    """Published units with their ports, parameters, ranges and state. A changed or outdated one shows its reason only."""
    from core.modelo.published_templates import list_published
    return list_published()


@router.get("/published-templates/{identity}/{version}")
def published_template(identity: str, version: str):
    """One certified unit with its complete document, ready to embed in a flowsheet."""
    from core.modelo.published_templates import PublishedTemplateError, load
    try:
        return load(identity, version)
    except PublishedTemplateError as error:
        raise HTTPException(404 if error.status == 'unknown' else 422,
                            {'message': str(error), 'diagnostics': error.diagnostics}) from error
