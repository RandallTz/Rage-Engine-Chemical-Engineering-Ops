"""Spatial execution (F7): systems of steady balances published by the deduction, on a mesh.

``problem`` reads the published equations and conditions as typed balances;
``mesh`` is the contract of cells and faces and ``structured`` its first
producer; ``recipe`` turns the data of the user into coefficients;
``finite_volume`` builds the conservative system, which ``linear`` solves; and
``execution`` joins them with the common results format. No module here knows
which physics it solves.
"""
from .errors import SpatialError
from .execution import prepare, resolve

__all__ = ['SpatialError', 'prepare', 'resolve']
