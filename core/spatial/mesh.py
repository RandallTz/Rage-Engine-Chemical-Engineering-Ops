"""The mesh contract ``rage.mesh`` v1: cells joined by faces, in plain arrays.

A mesh is a list of cells (volume, centre) and a list of faces. Each face has an
area, a unit normal that leaves its owner cell, the normal distance from the
face to the centre of each cell it joins, and either a neighbour cell or the
named boundary part it lies on. Nothing says how the cells were made, so a
structured box, triangles or polyhedra are the same contract. ``check`` tests
the geometry that conservation and consistency need.

In one dimension areas are 1, in two they are lengths: every total is per unit
of the missing extent.
"""
from dataclasses import dataclass

import numpy as np

from .errors import SpatialError
from .linear import pieces

FORMAT, VERSION = 'rage.mesh', 1
CLOSURE = 1e-9
ORTHOGONALITY = 1e-8


@dataclass(frozen=True)
class Mesh:
    volumes: np.ndarray         # (cells,)
    centres: np.ndarray         # (cells, dimension)
    regions: np.ndarray         # (cells,) region index; -1 is the background
    owner: np.ndarray           # (faces,) inner faces first, boundary faces last
    neighbour: np.ndarray       # (inner faces,)
    areas: np.ndarray           # (faces,)
    normals: np.ndarray         # (faces, dimension), from the owner outwards
    face_centres: np.ndarray    # (faces, dimension)
    owner_distance: np.ndarray  # (faces,) from the owner centre to the face, along the normal
    neighbour_distance: np.ndarray  # (inner faces,)
    parts: tuple                # names of the boundary parts
    part: np.ndarray            # (boundary faces,) index in ``parts``
    # Sizes along the coordinates when every cell and face is a box around its centre; the data that depend on position need them.
    cell_sizes: np.ndarray = None   # (cells, dimension)
    face_sizes: np.ndarray = None   # (boundary faces, dimension), zero along the normal

    @property
    def cells(self):
        return len(self.volumes)

    @property
    def dimension(self):
        return self.centres.shape[1]

    @property
    def inner(self):
        return len(self.neighbour)

    def on(self, name):
        """Positions, among the boundary faces, of one named part."""
        return np.flatnonzero(self.part == self.parts.index(name))


def _fail(message):
    raise SpatialError('invalid_mesh', 'mesh', message)


def check(mesh):
    """Refuse a mesh on which the balances would not close or the two-point flux would not be consistent."""
    n, faces, inner, d = mesh.cells, len(mesh.owner), mesh.inner, mesh.dimension
    shapes = {'centres': (n, d), 'regions': (n,), 'areas': (faces,), 'normals': (faces, d), 'face_centres': (faces, d), 'owner_distance': (faces,),
              'neighbour_distance': (inner,), 'part': (faces - inner,)}
    if not 1 <= d <= 3 or n < 1 or any(getattr(mesh, name).shape != shape for name, shape in shapes.items()):
        _fail('The arrays of the mesh do not have the sizes of its cells and faces.')
    numbers = (mesh.volumes, mesh.centres, mesh.areas, mesh.normals, mesh.face_centres, mesh.owner_distance, mesh.neighbour_distance)
    if not all(np.all(np.isfinite(a)) for a in numbers):
        _fail('The mesh has a number that is not finite.')
    if any(np.any(a <= 0) for a in (mesh.volumes, mesh.areas, mesh.owner_distance, mesh.neighbour_distance)):
        _fail('Every cell needs a positive volume, and every face a positive area with the cell centres on their own sides.')
    if any(a.size and (a.min() < 0 or a.max() >= top) for a, top in ((mesh.owner, n), (mesh.neighbour, n), (mesh.part, len(mesh.parts)))) or np.any(mesh.owner[:inner] == mesh.neighbour):
        _fail('A face joins cells or parts that do not exist.')
    if np.any(np.abs(np.sum(mesh.normals ** 2, axis=1) - 1) > CLOSURE):
        _fail('Every normal has unit length.')
    if (mesh.cell_sizes is None) != (mesh.face_sizes is None):
        _fail('The sizes of the cells and of the boundary faces are given together.')
    if mesh.cell_sizes is not None:
        if mesh.cell_sizes.shape != (n, d) or mesh.face_sizes.shape != (faces - inner, d) or np.any(np.abs(np.prod(mesh.cell_sizes, axis=1) - mesh.volumes) > CLOSURE * mesh.volumes) \
                or np.any(np.abs(np.prod(np.where(np.abs(mesh.normals[inner:]) > 0.5, 1.0, mesh.face_sizes), axis=1) - mesh.areas[inner:]) > CLOSURE * mesh.areas[inner:]):
            _fail('The sizes of a cell or of a boundary face do not give its volume or its area.')
    vectors = mesh.areas[:, None] * mesh.normals
    size, closure = np.zeros(n), np.zeros((n, d))
    for cells, sign, rows in ((mesh.owner, 1.0, slice(None)), (mesh.neighbour, -1.0, slice(None, inner))):
        size += np.bincount(cells, mesh.areas[rows], n)
        for axis in range(d):
            closure[:, axis] += sign * np.bincount(cells, vectors[rows, axis], n)
    if np.any(np.abs(closure) > CLOSURE * size[:, None]):
        _fail('Cell ' + str(int(np.argmax(np.max(np.abs(closure), axis=1) / size))) + ' is not closed by its faces.')
    # Divergence theorem with the position vector: d V = sum A (x_f - x_P).n, whatever the shape of the cell.
    volume = np.bincount(mesh.owner, mesh.areas * mesh.owner_distance, n) + np.bincount(mesh.neighbour, mesh.areas[:inner] * mesh.neighbour_distance, n)
    if np.any(np.abs(volume - d * mesh.volumes) > CLOSURE * d * mesh.volumes):
        _fail('The volume of cell ' + str(int(np.argmax(np.abs(volume / (d * mesh.volumes) - 1)))) + ' is not the one its faces enclose.')
    slack = 1e-14 * max(float(np.max(np.abs(mesh.face_centres))), float(np.max(np.abs(mesh.centres))))
    for cells, sign, distance, rows in ((mesh.owner, 1.0, mesh.owner_distance, slice(None)), (mesh.neighbour, -1.0, mesh.neighbour_distance, slice(None, inner))):
        arm = np.sum((mesh.face_centres[rows] - mesh.centres[cells]) * mesh.normals[rows], axis=1) * sign
        if np.any(np.abs(arm - distance) > ORTHOGONALITY * distance + 4 * slack):
            _fail('The distance from a cell centre to a face is not the one between their positions.')
    foot = mesh.centres[mesh.owner[inner:]] + mesh.owner_distance[inner:, None] * mesh.normals[inner:]
    if np.any(np.linalg.norm(mesh.face_centres[inner:] - foot, axis=1) > ORTHOGONALITY * mesh.owner_distance[inner:] + 4 * slack):
        raise SpatialError('not_orthogonal', 'mesh', 'The centre of a boundary face is not in front of the centre of its cell, so its condition would be used at another point.')
    if pieces(n, mesh.owner[:inner], mesh.neighbour) != 1:
        _fail('The cells of the mesh are not all joined: a mesh is one body.')
    joined = mesh.centres[mesh.neighbour] - mesh.centres[mesh.owner[:inner]]
    normal = mesh.owner_distance[:inner] + mesh.neighbour_distance
    if np.any(np.linalg.norm(joined - normal[:, None] * mesh.normals[:inner], axis=1) > ORTHOGONALITY * normal + 4 * slack):
        raise SpatialError('not_orthogonal', 'mesh', 'The line between two cell centres is not normal to their common face. The flux between two cells would not be consistent; '
                           'this discretization needs an orthogonal mesh.')
    return mesh
