"""Spatial execution (F7): steady conduction published by the deduction, on structured meshes.

``problem`` reads the published equation and its conditions, ``mesh`` places the
cells, ``finite_volume`` builds and solves the conservative system, and
``execution`` joins them with the recipe and the common results format.
"""
from .errors import SpatialError
from .execution import prepare, resolve

__all__ = ['SpatialError', 'prepare', 'resolve']
