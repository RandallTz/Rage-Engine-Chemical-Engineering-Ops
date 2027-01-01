"""Routes of the process simulator (`/plants`). The solution itself runs in /modelo/resolver, which these routes do not repeat.

  POST /plants/calculation {plant}          -> unit of each equipment, what is missing, and the flowsheet when it is complete
  POST /plants/result      {plant, result}  -> that flowsheet's result as streams, equipment and balances of the plant
"""
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from backend import flowsheet_start, plant_calculation  # noqa: F401  (the first one lets the Engine keep the units of a column)
from backend.cancellable import cancellable_post
from core.modelo import ErrorModelo
from core.resultados import ErrorResultados

router = APIRouter(prefix='/plants', tags=['plants'])


def _answer(body, fields, call):
    try:
        if not isinstance(body, dict) or set(body) != set(fields):
            raise plant_calculation.PlantInputError('Expected ' + ' and '.join(fields) + ' only.')
        return call(*(body[key] for key in fields))
    except plant_calculation.PlantInputError as error:
        raise HTTPException(422, {'message': str(error), 'diagnostics': error.diagnostics}) from error
    except (ErrorModelo, ErrorResultados, ValueError) as error:
        diagnostics = getattr(error, 'diagnostics', None) or [{'code': 'plant_result_invalid', 'path': 'result', 'message': str(error)}]
        raise HTTPException(422, {'message': str(error), 'diagnostics': diagnostics}) from error


@cancellable_post(router, '/calculation')
def calculate(body: Any = Body(...)):
    return _answer(body, ('plant',), plant_calculation.calculation)


@cancellable_post(router, '/result')
def result(body: Any = Body(...)):
    return _answer(body, ('plant', 'result'), plant_calculation.summary)
