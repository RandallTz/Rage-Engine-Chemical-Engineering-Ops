"""Portable JSON encoding of typed expressions and replayed graphs; never pickle, never eval.

An expression is a table of nodes that refer to earlier nodes, so shared parts are written once.
Decoding builds only the constructions listed here, checks that each one is exactly the recorded
node (same class, same arguments in the same order, unevaluated forms kept) and rejects anything
else. What cannot be encoded raises `Unencodable`; the caller then keeps nothing on disk.
The text is deterministic: it holds no address, path, date or hash-order dependence.
"""
import builtins
from dataclasses import fields, is_dataclass
import keyword
import math
import re
from types import MappingProxyType

import numpy as np
import sympy as sp
from sympy.core.assumptions import _assume_defined
from sympy.core.symbol import Str

from . import operators
from .constants import UnitBasis
from .domains import BoundaryPart, DomainPremise, SpatialDomain
from .graph import EquationGraph, EquationNode
from .proofs import structure
from .validity import HoldsForState, HoldsOnInterval


class Unencodable(ValueError):
    pass


# Names of symbols and functions end up in the source text that `lambdify` generates, where builtins,
# numpy, numpy.linalg and math are in scope. An identifier alone is not enough: `eval(bytes((...)))`
# needs nothing but identifiers and integers.
_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]*', re.ASCII)
_RESERVED = frozenset(dir(builtins)) | frozenset(keyword.kwlist) | {'builtins', 'math', 'numpy', 'scipy', 'sympy'}
_CALLABLE = _RESERVED | frozenset(dir(np)) | frozenset(dir(np.linalg)) | frozenset(dir(math))


def checked_name(name, function=False):
    """A name that generated code can only read as a quantity of the model; anything else is refused."""
    if (not isinstance(name, str) or not _NAME.fullmatch(name) or name.startswith('__') or len(name) > 256
            or name in (_CALLABLE if function else _RESERVED)):
        raise ValueError('Not a name of a model quantity.')
    return name


CONSTANTS = {'pi': sp.pi, 'e': sp.E, 'oo': sp.oo, '-oo': -sp.oo, 'true': sp.true, 'false': sp.false,
             'reals': sp.S.Reals, 'empty': sp.S.EmptySet}
_CONSTANT_NAMES = {value: name for name, value in CONSTANTS.items()}


def _uncached(cls, arguments):
    """An unevaluated application or power, built without SymPy's cache.

    That cache answers by equality. Two equal symbols can carry differently written assumptions, and
    those are part of the printed text that signatures use; reading a file must neither receive the
    other declaration nor leave this one for a later deduction.
    """
    if cls is sp.Pow:
        base, exponent = arguments
        value = sp.Expr.__new__(cls, base, exponent)
        value.is_commutative = base.is_commutative and exponent.is_commutative
        return value
    return sp.core.function.Application.__new__.__wrapped__(cls, *arguments, evaluate=False)


def _from_args(cls):
    return lambda *args: cls._from_args(args)


def _unevaluated(cls):
    if cls is sp.Pow or issubclass(cls, sp.Function) and '__new__' not in vars(cls):
        return lambda *args: _uncached(cls, args)
    return lambda *args: cls(*args, evaluate=False)


CLASSES = {
    'Add': (sp.Add, _from_args(sp.Add)), 'Mul': (sp.Mul, _from_args(sp.Mul)),
    'Tuple': (sp.Tuple, sp.Tuple), 'Interval': (sp.Interval, sp.Interval), 'FiniteSet': (sp.FiniteSet, sp.FiniteSet),
    'Subs': (sp.Subs, sp.Subs), 'Integral': (sp.Integral, sp.Integral), 'Sum': (sp.Sum, sp.Sum),
    **{cls.__name__: (cls, _unevaluated(cls)) for cls in (
        sp.Pow, sp.exp, sp.log, sp.sin, sp.cos, sp.tan, sp.cot, sp.Abs, sp.Min, sp.Max, sp.Derivative,
        sp.Heaviside, sp.Eq, sp.Ne, sp.Lt, sp.Le, sp.Gt, sp.Ge, sp.And, sp.Or, sp.Not, sp.Contains, sp.Union,
        operators.Divergence, operators.Gradient, operators.VolumeIntegral, operators.BoundaryFlux, operators.StateDifferential,
        operators.BoundaryTrace, operators.NormalDerivative, operators.NormalComponent,
        operators.ChartVector, operators.ChartTensor, operators.Contraction, operators.Advection, operators.ComponentSum, HoldsOnInterval, HoldsForState)}}
_CLASS_NAMES = {cls: name for name, (cls, _) in CLASSES.items()}

# Recorded types: dataclasses by field order, other objects by their attributes. A module that owns
# another type registers it here; a file can only name a registered type.
RECORDS = {cls.__name__: cls for cls in (EquationNode, DomainPremise, BoundaryPart, SpatialDomain, EquationGraph)}


def register(name, cls):
    if RECORDS.setdefault(name, cls) is not cls:
        raise ValueError('Repeated recorded type: ' + name)


class Encoder:
    def __init__(self):
        self.nodes = []
        self._rows = {}
        self._objects = {}

    def expression(self, value):
        if not isinstance(value, sp.Basic):
            raise Unencodable('Expected a typed expression, not ' + type(value).__name__)
        # By object and then by complete row, never by equality: equal expressions can differ in the
        # precision of a number or in the written assumptions of a symbol.
        if id(value) not in self._objects:
            row = self._row(value)
            key = repr(row)
            if key not in self._rows:
                self.nodes.append(row)
                self._rows[key] = len(self.nodes) - 1
            self._objects[id(value)] = (self._rows[key], value)
        return self._objects[id(value)][0]

    def _row(self, value):
        if type(value) is sp.Symbol:
            return ['symbol', value.name, [[k, v] for k, v in value._assumptions_orig.items()]]
        if value.is_Integer:
            return ['integer', str(value.p)]
        if value.is_Rational:
            return ['rational', str(value.p), str(value.q)]
        if isinstance(value, sp.Float):
            sign, mantissa, exponent, bits = value._mpf_
            return ['float', int(sign), str(int(mantissa)), int(exponent), int(bits), value._prec]
        if type(value) is UnitBasis:
            return ['unit', value.base]
        if type(value) is Str:
            return ['text', value.name]
        if value in _CONSTANT_NAMES:
            return ['constant', _CONSTANT_NAMES[value]]
        if isinstance(value, sp.core.function.AppliedUndef):
            assumptions = dict(value.func._kwargs)
            if any(type(v) is not bool for v in assumptions.values()):
                raise Unencodable('Unsupported declared function: ' + str(value.func))
            return ['function', value.func.__name__, [[k, v] for k, v in assumptions.items()], [self.expression(a) for a in value.args]]
        name = _CLASS_NAMES.get(type(value))
        if name is None:
            raise Unencodable('Unsupported expression node: ' + type(value).__name__)
        return [name, [self.expression(a) for a in value.args]]

    def value(self, item):
        """Plain data, containers and the recorded types; every container keeps its order."""
        if item is None or type(item) in (bool, int, str):
            return item
        if type(item) is float:
            return {'float': item.hex()}
        if isinstance(item, sp.Basic):
            return {'x': self.expression(item)}
        if type(item) is tuple:
            return {'tuple': [self.value(v) for v in item]}
        if type(item) is list:
            return [self.value(v) for v in item]
        if type(item) is dict:
            return {'dict': [[self.value(k), self.value(v)] for k, v in item.items()]}
        if type(item) in (set, frozenset):
            rows = sorted(item, key=lambda v: structure(v) if isinstance(v, sp.Basic) else repr(v))
            return {type(item).__name__: [self.value(v) for v in rows]}
        if type(item) is MappingProxyType:
            return {'mapping': [[self.value(k), self.value(v)] for k, v in item.items()]}
        if type(item) is np.ndarray and item.dtype == np.float64 and item.ndim == 1:
            return {'array': [float(v).hex() for v in item]}
        for name, cls in RECORDS.items():
            if type(item) is cls:
                if is_dataclass(cls):
                    return {name: [self.value(getattr(item, field.name)) for field in fields(cls)]}
                return {name: [[key, self.value(v)] for key, v in vars(item).items()]}
        raise Unencodable('Unsupported recorded value: ' + type(item).__name__)


class Decoder:
    def __init__(self, nodes):
        self.nodes = []
        if not isinstance(nodes, list):
            raise ValueError('Invalid expression table.')
        for row in nodes:
            self.nodes.append(self._build(row))

    def _arguments(self, indices):
        if not isinstance(indices, list) or any(type(i) is not int or not 0 <= i < len(self.nodes) for i in indices):
            raise ValueError('An expression refers to a missing node.')
        return tuple(self.nodes[i] for i in indices)

    def _build(self, row):
        kind = row[0]
        if kind == 'symbol':
            _, name, assumptions = row
            assumptions = self._typing(assumptions)
            return sp.Symbol(checked_name(name), **assumptions)
        if kind == 'integer':
            return sp.Integer(int(row[1]))
        if kind == 'rational':
            value = sp.Rational(int(row[1]), int(row[2]))
            if str(value.q) != row[2]:
                raise ValueError('A rational number is not in lowest terms.')
            return value
        if kind == 'float':
            _, sign, mantissa, exponent, bits, precision = row
            if any(type(v) is not int for v in (sign, exponent, bits, precision)) or not 1 <= precision <= 4096:
                raise ValueError('Invalid floating-point number.')
            value = sp.Float._new((sign, sp.external.gmpy.MPZ(int(mantissa)), exponent, bits), precision, zero=False)
            if value._mpf_ != (sign, int(mantissa), exponent, bits):
                raise ValueError('Invalid floating-point number.')
            return value
        if kind == 'unit':
            return UnitBasis(row[1])
        if kind == 'text':
            return Str(checked_name(row[1]))
        if kind == 'constant':
            return CONSTANTS[row[1]]
        if kind == 'function':
            _, name, assumptions, indices = row
            assumptions = self._typing(assumptions)
            value = sp.Function(checked_name(name, function=True), **assumptions)
            value = _uncached(value, self._arguments(indices))
            if value.func._kwargs != assumptions:
                raise ValueError('A declared function lost its assumptions.')
        elif kind in CLASSES:
            cls, build = CLASSES[kind]
            indices = row[1]
            value = build(*self._arguments(indices))
            if type(value) is not cls:
                raise ValueError('An expression node changed its type: ' + kind)
        else:
            raise ValueError('Unknown expression node: ' + str(kind))
        arguments = self._arguments(indices)
        if len(value.args) != len(arguments) or any(a is not b and structure(a) != structure(b) for a, b in zip(value.args, arguments)):
            raise ValueError('An expression node changed its arguments: ' + kind)
        return value

    @staticmethod
    def _typing(assumptions):
        # In the declared order: it is part of the printed text, and so of every signature.
        assumptions = dict(assumptions)
        if any(k not in _assume_defined or type(v) is not bool for k, v in assumptions.items()):
            raise ValueError('Invalid symbol or function declaration.')
        return assumptions

    def value(self, item):
        if item is None or type(item) in (bool, int, str):
            return item
        if isinstance(item, list):
            return [self.value(v) for v in item]
        (kind, body), = item.items()
        if kind == 'float':
            return float.fromhex(body)
        if kind == 'x':
            return self._arguments([body])[0]
        if kind == 'tuple':
            return tuple(self.value(v) for v in body)
        if kind == 'dict':
            return {self.value(k): self.value(v) for k, v in body}
        if kind in ('set', 'frozenset'):
            return {'set': set, 'frozenset': frozenset}[kind](self.value(v) for v in body)
        if kind == 'mapping':
            return MappingProxyType({self.value(k): self.value(v) for k, v in body})
        if kind == 'array':
            return np.array([float.fromhex(v) for v in body], dtype=np.float64)
        if kind in RECORDS:
            cls = RECORDS[kind]
            if is_dataclass(cls):
                if len(body) != len(fields(cls)):
                    raise ValueError('Invalid recorded type: ' + kind)
                return cls(*(self.value(v) for v in body))
            result = cls.__new__(cls)
            for key, v in body:
                if not isinstance(key, str) or not re.fullmatch('[A-Za-z_][A-Za-z0-9_]*', key) or key.startswith('__'):
                    raise ValueError('Invalid recorded attribute.')
                result.__dict__[key] = self.value(v)
            return result
        raise ValueError('Unknown recorded value: ' + str(kind))


def pack(value):
    """The JSON body of a value. It is written only if reading it gives the same body again."""
    def body(item):
        encoder = Encoder()
        encoded = encoder.value(item)
        return {'nodes': encoder.nodes, 'value': encoded}
    try:
        packed = body(value)
        if body(unpack(packed)) != packed:
            raise Unencodable('The encoded value does not read back identically.')
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as error:
        raise error if isinstance(error, Unencodable) else Unencodable(str(error)) from error
    return packed


def unpack(body):
    return Decoder(body['nodes']).value(body['value'])
