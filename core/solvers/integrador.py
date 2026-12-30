"""
Integrador temporal genérico con eventos de firma discreta.

El sistema que se integra ofrece:

    rhs(t, y)    -> dy/dt (np.ndarray)
    firma(t, y)  -> valor hashable que describe su régimen discreto
                    (por ejemplo, el conjunto de fases presentes de cada volumen)

y, opcionalmente,

    dominio(t, y) -> valores que deben ser >= 0 (por ejemplo, cantidades que no
                    pueden ser negativas); describir_dominio(k) -> texto
    admite(firma) -> None, o el motivo por el que el modelo no admite ese
                    régimen (un supuesto declarado deja de cumplirse): la
                    trayectoria se detiene en el instante del cambio, con
                    código `politica_incumplida`

y nada más: el integrador no sabe qué significa la firma. Si cambia dentro de
un paso, se localiza el instante por bisección sobre la salida densa, se
re-integra desde el último estado aceptado hasta ese instante con un
integrador nuevo (sin promediar a través de la arista de las propiedades) y
se reinicia ahí. Un `Detencion` lanzado por rhs detiene la trayectoria con
su código (por ejemplo, una fase que se extrae y ya no existe); cualquier
otro error en una etapa se reintenta con un paso menor y, si persiste, también
detiene.

Si un valor de dominio se vuelve negativo dentro de un paso, el instante se
localiza por bisección sobre la salida densa y la trayectoria se DETIENE ahí
(código `agotamiento`, o el que dé `domain_stop(k, t)` si el sistema lo
declara): nunca se recorta ni se sigue con valores fuera de dominio. Un valor nulo en t = 0 con derivada negativa detiene en t = 0.

`interior_margins` (optional) lists the margins that are also read inside each accepted step, on its dense output: at
the quarter points and at the minimum of the parabola through the nearest ones, or at the crossing of the lines on both
sides of a kink, when it would be the smallest value so far. `margins_inside(t, y)` and `rhs_inside(t, y)`, where offered, replace `dominio` and `rhs` for these readings, so
that they leave the trajectory unchanged. A value outside the domain that neither the declared tolerance nor its own round-off covers rejects the
step, which is repeated with a quarter of its length until the crossing is located. `Trayectoria.interior` keeps the
smallest value of each step. A finite number of readings cannot prove that no shorter excursion exists.

Métodos: Dormand-Prince 5(4) (scipy RK45, por omisión) o BDF implícito de
orden variable (scipy BDF, para sistemas rígidos), con tolerancias por componente.

Optional shared event protocol:
    event_state(t, y) -> (signature, margins)
Margins have fixed positional identities and contain finite nonnegative scalars
or None when inactive. Their meaning belongs to the system. Probes must preserve
the RHS evaluation context. The solver checks quarter points, retries steep
margin falls, limits the next step by their trend and brackets the first changed
interior check. This is a finite resolution heuristic, not a proof that arbitrary
closed windows are absent. Systems without this hook keep endpoint detection.

Reading a trajectory: a dense value outside its domain between two admissible
accepted points is accepted when the declared absolute and relative tolerance
of the states covers it (a state that touches its bound and returns); otherwise
the suffix is integrated again with half the step, at most REFINE_LIMIT times
per run, and then the trajectory stops at the located crossing. `sample` reads
the requested times that the run reaches and its last admissible point.
A system with `passes_tangent_zero = True` also continues past a stop when its
state, within that tolerance, comes back from the bound; a real crossing leaves
the tolerance and keeps its stop.
"""

from contextvars import ContextVar
from dataclasses import dataclass, field

import numpy as np
from scipy.integrate import BDF, RK45

from core.cancellation import check as check_cancelled

METODOS = {"RK45": RK45, "BDF": BDF}

# Same dimensionless margin resolution used by the network coordinator. The
# system supplies the physical meaning; this module knows no phases/packages.
MARGIN_FLOOR = 1e-8
MARGIN_RATIO = 0.5
MARGIN_MIN_STEP = 1e-8
# Restarts of one run caused by reading its dense output: 8 halvings divide the step by 256.
REFINE_LIMIT = 8


def _event_state(system, t, y, seen=None):
    check_cancelled()
    _check_domain(system, t, y, seen)
    if not hasattr(system, 'event_state'):
        return system.firma(t, y), ()
    signature, margins = system.event_state(t, y)
    margins = tuple(margins)
    if any(value is not None and (not np.isfinite(value) or value < 0) for value in margins):
        raise ValueError('Event margins must be finite nonnegative scalars or None.')
    return signature, margins


def _falling_margin(samples):
    for (_, previous), (_, current) in zip(samples, samples[1:]):
        if len(previous) != len(current):
            raise ValueError('Event margin identities must remain stable during a run.')
        if any(a is not None and b is not None and a > MARGIN_FLOOR and b < MARGIN_RATIO*a for a, b in zip(previous, current)):
            return True
    return False


def _margin_step(previous, current, maximum, minimum):
    ta, before = previous
    tb, after = current
    step = maximum
    for a, b in zip(before, after):
        if a is not None and b is not None and MARGIN_FLOOR < b < a:
            distance = b*(tb-ta)/(a-b)
            step = min(step, 4*(1-MARGIN_RATIO)*distance*0.75)
    return max(step, minimum)


class Detencion(Exception):
    def __init__(self, codigo, mensaje):
        super().__init__(mensaje)
        self.codigo, self.mensaje = codigo, mensaje


class DomainViolation(Detencion):
    """A trial point failed a declared nonnegative domain margin."""
    def __init__(self, system, index, t, step=None):
        name = system.describir_dominio(index) if hasattr(system, 'describir_dominio') else f'domain {index}'
        self.index, self.time, self.step = index, float(t), step
        self.variable, self.bound = str(name), 'declared margin >= 0'
        super().__init__('agotamiento', f'{name}: declared margin >= 0 violated at t = {t:.12g}' +
                         (f'; step h = {step:.12g}' if step is not None else ''))
        named = _domain_stop(system, index, self.time)
        if named is not None:
            self.args, self.codigo, self.mensaje, self.premise = named.args, named.codigo, named.mensaje, named.premise


def _domain_stop(system, index, t):
    """The system's own reason for leaving domain `index` (a Detencion with its `premise`), or None for depletion."""
    return system.domain_stop(index, t) if hasattr(system, 'domain_stop') else None


def _check_domain(system, t, y, seen=None):
    outside = _fuera(system, t, y, seen)
    if outside:
        raise DomainViolation(system, outside[0], t)


def _dense(system, dense):
    def checked(t):
        value = dense(t)
        _check_domain(system, t, value)
        return value
    checked.raw = dense      # the bare interpolant: evaluating it never calls the system (used by previews)
    return checked


@dataclass
class Trayectoria:
    tramos: list = field(default_factory=list)          # (t0, t1, dense_output)
    eventos: list = field(default_factory=list)         # (codigo, t, firma_antes, firma_despues, mensaje)
    t_fin: float = 0.0
    y_fin: np.ndarray = None
    detenida: Detencion = None
    pasos: int = 0
    rechazos: int = 0
    event_contexts: dict = field(default_factory=dict)
    interior: dict = field(default_factory=dict)        # (t0, t1) of a segment -> its interior_minima
    _refine: object = field(default=None, repr=False)

    def y(self, t):
        for index, (t0, t1, d) in enumerate(self.tramos):
            if t0 <= t <= t1 + 1e-15 * max(1.0, abs(t1)):
                try:
                    return d(min(t, t1))
                except DomainViolation as error:
                    if self._refine is None:
                        raise
                    return self._refine(index, t, error)
        if self.y_fin is not None and abs(t - self.t_fin) <= 1e-12 * max(1.0, abs(t)):
            return self.y_fin
        raise ValueError(f"t = {t} fuera de la trayectoria [0, {self.t_fin}]")

    def sample(self, times):
        """(times, states) at the requested times the run reaches, always with its last admissible point.

        Reading can locate a stop that the accepted steps skipped; the later times are then dropped."""
        rows = {}
        for t in sorted(set(times) | {float(self.t_fin)}):
            try:
                rows[t] = self.y(t)
            except (DomainViolation, ValueError):
                if t <= self.t_fin:
                    raise
                rows = {s: y for s, y in rows.items() if s <= self.t_fin}
                break
        if not rows or max(rows) < self.t_fin:
            rows[float(self.t_fin)] = np.array(self.y_fin, dtype=float)
        return list(rows), list(rows.values())


def _rk(sistema, t0, y0, tf, rtol, atol, max_step, metodo="RK45", first_step=None, domain_jac=False):
    # first_step skips scipy's initial-step probe, which evaluates the right-hand side one guessed step ahead: after
    # a stop raised beyond the current point that probe could land past the same stop.
    extra = {"first_step": min(first_step, tf - t0)} if first_step is not None and tf - t0 > 0 else {}
    def rhs(t, y):
        check_cancelled()      # an abandoned request stops here; a run without a stop scope is unaffected
        _check_domain(sistema, t, y)
        return sistema.rhs(t, y)
    if metodo == 'BDF' and callable(getattr(sistema, 'jacobian', None)):
        def jacobian(t, y):
            check_cancelled()
            _check_domain(sistema, t, y)
            return sistema.jacobian(t, y)
        extra['jac'] = jacobian
    elif metodo == 'BDF' and domain_jac:
        def domain_jacobian(t, y):
            base = rhs(t, y)
            result = np.empty((len(y), len(y)))
            for k in range(len(y)):
                step = np.sqrt(np.finfo(float).eps) * max(abs(y[k]), 1.)
                violated, stop = None, None
                for _ in range(20):
                    for sign in (1., -1.):
                        trial = y.copy()
                        trial[k] += sign * step
                        if trial[k] == y[k]:
                            continue
                        try:
                            result[:, k] = (rhs(t, trial) - base) / (trial[k] - y[k])
                        except DomainViolation as error:
                            violated = error.index
                            continue
                        except Detencion as error:      # the system has no state at this trial point (e.g. an amount below zero)
                            stop = error
                            continue
                        break
                    else:
                        step *= .1
                        continue
                    break
                else:
                    raise stop if stop is not None and violated is None else DomainViolation(sistema, violated or 0, t)
            return result
        extra['jac'] = domain_jacobian
    try:
        return METODOS[metodo](rhs, t0, np.array(y0, dtype=float), tf, rtol=rtol, atol=atol, max_step=max_step,
                               **extra)
    except Detencion as error:
        if (isinstance(error, DomainViolation) and metodo == 'BDF' and not domain_jac
                and not callable(getattr(sistema, 'jacobian', None)) and error.time == t0):
            return _rk(sistema, t0, y0, tf, rtol, atol, max_step, metodo, first_step, True)
        if first_step is not None:
            raise
        # SciPy's guessed initial Euler probe can leave a physical domain even
        # when the initial state and the actual trajectory are admissible.
        # Revalidate the real initial RHS, then use a tolerance-scaled first
        # step. Ordinary stage rejection/location still governs that step.
        initial = np.asarray(y0,dtype=float)
        rate = np.asarray(rhs(t0,initial),dtype=float)
        moving = np.abs(rate)>0
        scale = np.abs(initial)+np.asarray(atol,dtype=float)/rtol
        times = np.broadcast_to(scale,rate.shape)[moving]/np.abs(rate[moving])
        step = min(max_step,tf-t0,.01*float(np.min(times)) if times.size else tf-t0)
        if not np.isfinite(step) or step<=0 or t0+step==t0:
            raise
        return _rk(sistema,t0,initial,tf,rtol,atol,max_step,metodo,first_step=step)


# Margins that are on their bound (<= 0) at the start of the current step and whose rate is not outward there.
# A trial stage or the endpoint of that step may undershoot such a margin by the cancellation of an explicit
# Runge-Kutta combination (a state exactly on its bound whose true growth is of high order); the undershoot is a
# violation only when the margin is still moving outward at that point (the sign of its derivative decides).
#
# The admission state belongs to one step generator (one run), never to the system or the module: it is the
# active scope while that generator executes a step and is empty otherwise, so interleaved runs of one system
# (a live session and its replay, or a restart) cannot read each other's admitted margins.
class _Admission:
    entry = None            # (frozenset of margin indices, horizon) or None


_ACTIVE = ContextVar('integrator_admission', default=None)


def _scoped(admission, generator):
    """Resume `generator` with `admission` as the active scope; the scope is empty between resumptions."""
    try:
        while True:
            token = _ACTIVE.set(admission)
            try:
                value = next(generator)
            except StopIteration as stop:
                return stop.value
            finally:
                _ACTIVE.reset(token)
            yield value
    finally:
        token = _ACTIVE.set(admission)
        try:
            generator.close()
        finally:
            _ACTIVE.reset(token)
            admission.entry = None


def _rate_not_outward(sistema, t, y, indices, horizon, read=None):
    """Indices whose margin does not decrease along the right-hand side at (t, y); [] if it cannot be evaluated.

    `read` is the reader of a reading inside a step, whose rate must not affect later evaluations either."""
    rhs = sistema.rhs if read is None else getattr(sistema, 'rhs_inside', sistema.rhs)
    read = read or sistema.dominio
    try:
        margins = np.asarray(read(t, y), dtype=float)
        rate = np.asarray(rhs(t, y), dtype=float)
        predicted = np.asarray(read(t + horizon, y + horizon * rate), dtype=float)
    except Exception:  # noqa: BLE001 - an unevaluable point is not an admissible one
        return []
    return [k for k in indices if np.isfinite(predicted[k]) and predicted[k] >= margins[k]]


def _admit_bound_states(sistema, t, y, horizon_time):
    """Record the margins on their bound at an accepted step start that do not leave it (rate sign)."""
    admission = _ACTIVE.get()
    if admission is not None:
        admission.entry = None
    if not hasattr(sistema, "dominio"):
        return
    margins = sistema.dominio(t, y)
    on_bound = [k for k, v in enumerate(margins) if v <= 0]
    if on_bound:
        horizon = 1e-7 * max(horizon_time, 1e-300)
        keep = _rate_not_outward(sistema, t, y, on_bound, horizon)
        if keep and admission is not None:
            admission.entry = (frozenset(keep), horizon)


def _inside_reader(sistema):
    """`margins_inside(t, y)`, where offered, is `dominio` without an effect on later evaluations (such as a starting state)."""
    return getattr(sistema, 'margins_inside', sistema.dominio)


def _fuera(sistema, t, y, seen=None, read=None):
    """Índices de dominio con valor negativo, o [] (sin dominio declarado: nunca). `seen` keeps the margins read, by time."""
    if not hasattr(sistema, "dominio"):
        return []
    d = (read or sistema.dominio)(t, y)
    if seen is not None:
        seen[t] = d
    bad = [k for k, v in enumerate(d) if not v >= 0]
    admission = _ACTIVE.get()
    admitted = admission.entry if admission is not None else None
    if bad and admitted:
        keep = [k for k in bad if k in admitted[0]]
        if keep:
            inward = _rate_not_outward(sistema, t, y, keep, admitted[1], read)
            bad = [k for k in bad if k not in keep or k not in inward]
    return bad


def _within_tolerance(sistema, t, y, rtol, atol, read=None):
    """`y` moved into its domain by the least change that the declared tolerance of one state per margin covers, or None."""
    y = np.array(y, dtype=float)
    for k in _fuera(sistema, t, y, read=read):
        margins = read or sistema.dominio       # a system without limits has none to read
        tolerance = np.broadcast_to(atol, y.shape) + rtol * np.abs(y)
        for j, sign in ((j, sign) for j in range(len(y)) for sign in (1., -1.)):
            trial, base = y.copy(), y[j]
            trial[j] = base + sign * tolerance[j]
            if not margins(t, trial)[k] >= 0:
                continue
            lo, hi = 0., 1.
            for _ in range(60):
                m = 0.5 * (lo + hi)
                trial[j] = base + sign * m * tolerance[j]
                lo, hi = (lo, m) if margins(t, trial)[k] >= 0 else (m, hi)
            trial[j] = base + sign * hi * tolerance[j]
            y = trial
            break
        else:
            return None
    return None if _fuera(sistema, t, y, read=read) else y


def _round_off(read, t, y, index, value):
    """Whether a negative margin is within the rounding of its own terms, seen in its spread at neighbouring times.

    A limit touched exactly at a time that the data prescribe can read -1.8e-15 there, and no state tolerance covers it."""
    near = [float(read(t*(1 + k*np.finfo(float).eps), y)[index]) for k in range(-8, 9)]
    return value >= -4*(max(near) - min(near))


def _magnitude_zero(rows, i):
    """(time, value) of the bottom of |q| - L between rows i and i+1, for a quadratic q through four readings; or None."""
    near = np.array(rows[max(0, min(i-1, len(rows)-4)):][:4])
    (tb, _), (tc, _) = rows[i:i+2]
    if len(near) < 4 or not np.all(np.isfinite(near)):
        return None
    tau = (near[:, 0]-tb)/(tc-tb)
    side = np.where(near[:, 0] <= tb, 1., -1.)       # q changes its sign between the two rows
    try:
        c0, c1, c2, bound = np.linalg.solve(np.column_stack([np.ones(4), tau, tau**2, -side]), side*near[:, 1])
    except np.linalg.LinAlgError:
        return None
    if not np.all(np.isfinite([c0, c1, c2, bound])):
        return None
    zeros = [z.real for z in np.roots([c2, c1, c0]) if z.imag == 0 and 0 < z.real < 1]
    return (tb+zeros[0]*(tc-tb), -bound) if len(zeros) == 1 else None


def _line_crossing(rows, i):
    """(time, value) where the lines on both sides of rows i and i+1 cross between them, or None."""
    if not 1 <= i <= len(rows)-3:
        return None
    (ta, a), (tb, b), (tc, c), (td, d) = rows[i-1:i+3]
    left, right = (b-a)/(tb-ta), (d-c)/(td-tc)
    if not (np.isfinite(left+right) and left < 0 < right):
        return None
    t = (c - b + left*tb - right*tc)/(left-right)
    return (t, b + left*(t-tb)) if tb < t < tc else None


def _read_kink(rows, lowest, read, budget=10):
    """The readings of one margin, with those that locate a kink such as the zero of q in |q| - bound.

    No parabola sees it. Its position follows from a smooth q that changes sign between two readings, or, for a kink
    of max or min, from the lines on its two sides. It is read while it promises a smaller value, the first time less
    than half of the smallest one; the new reading then gives a better position."""
    misses, promise = 0, .5
    end = min((0, -1), key=lambda j: rows[j][1])
    near, following = rows[end], rows[1 if end == 0 else -2]
    if (near[1] == min(v for _, v in rows) and 0 < near[1] < .05*(max(v for _, v in rows)-near[1]) and near[1] < following[1]):
        # An end of the step close to the limit: at this distance |q| - bound would touch zero, a margin that leaves would not fall.
        t = near[0] + (following[0]-near[0])*near[1]/(following[1]-near[1])
        if min(near[0], following[0]) < t < max(near[0], following[0]):
            rows, promise = sorted([*rows, (t, read(t))]), 1.
    while budget and misses < 2:
        smallest = min(range(len(rows)), key=lambda j: rows[j][1])
        value, best = rows[smallest][1], None
        goal = min(promise*value if value > 0 else value, lowest)    # down to the bottom: a tolerance may cover its edge
        for locate in (_magnitude_zero, _line_crossing):
            for i in (smallest-1, smallest):
                found = locate(rows, i) if 0 <= i <= len(rows)-2 else None
                if (found and found[1] < goal and (best is None or found[1] < best[1])
                        and all(found[0] != t for t, _ in rows)):
                    best = found
            if best is not None:
                break
        if best is None:
            break
        rows = sorted([*rows, (best[0], read(best[0]))])
        misses = 0 if min(v for _, v in rows) < value else misses+1
        budget, promise = budget-1, 1.
    return rows


def interior_minima(sistema, segment, lowest=None, seen=None):
    """{index: (smallest margin found inside one accepted step, its time)} for the system's `interior_margins`.

    `lowest` holds the smallest values of the run so far: an estimated minimum is only read when it would be smaller."""
    indices = getattr(sistema, 'interior_margins', ())
    if not indices:
        return {}
    start, end, dense = segment
    raw, seen, lowest = getattr(dense, 'raw', dense), seen or {}, lowest or {}
    margins = _inside_reader(sistema)

    def read(t):
        return seen[t] if t in seen else margins(t, raw(t))

    readings = {t: read(t) for t in [start+(end-start)*k/4 for k in range(4)] + [end]}
    found = {}
    for index in indices:
        rows = sorted((t, float(values[index])) for t, values in readings.items())
        for _ in range(3):
            smallest = min(range(len(rows)), key=lambda j: rows[j][1])
            (ta, a), (tb, b), (tc, c) = rows[max(0, min(smallest-1, len(rows)-3)):][:3]
            if not ta < tb < tc or not np.isfinite(a+b+c):
                break
            slope = (b-a)/(tb-ta)
            curvature = ((c-b)/(tc-tb) - slope)/(tc-ta)
            if not curvature > 0:
                break
            vertex = 0.5*(ta+tb) - slope/(2*curvature)
            estimate = a + slope*(vertex-ta) + curvature*(vertex-ta)*(vertex-tb)
            if (not start < vertex < end or any(vertex == t for t, _ in rows)
                    or not estimate < min(rows[smallest][1], lowest.get(index, np.inf))):
                break
            rows = sorted([*rows, (vertex, float(read(vertex)[index]))])
        rows = _read_kink(rows, lowest.get(index, np.inf), lambda t: float(read(t)[index]))
        t, value = min(rows, key=lambda row: row[1])
        found[index] = value, t
    return found


def _interior(sistema, segment, lowest, rtol, atol, seen=None):
    """`interior_minima` of a step, or a DomainViolation where a value leaves its domain by more than the tolerance."""
    found = interior_minima(sistema, segment, lowest, seen)
    for index, (value, t) in found.items():
        if value >= 0:
            continue
        read, y = _inside_reader(sistema), getattr(segment[2], 'raw', segment[2])(t)
        if not _round_off(read, t, y, index, value) and _within_tolerance(sistema, t, y, rtol, atol, read) is None:
            raise DomainViolation(sistema, index, t, segment[1]-segment[0])
    return found


def _keep_interior(tray, segment, found, lowest):
    tray.interior[segment[:2]] = found
    for index, (value, _) in found.items():
        lowest[index] = min(value, lowest.get(index, np.inf))


def _past_tangent(sistema, tray, t_final, rtol, atol, max_step, h_min, metodo):
    """(segments, t, y) from a domain stop to the first point where the margin moves inward again, or None.

    The right-hand side is evaluated on the state moved inside by at most the declared tolerance."""
    k, t, y, segments = tray.detenida.index, tray.t_fin, np.array(tray.y_fin, dtype=float), []

    def rhs(tt, yy):
        inside = _within_tolerance(sistema, tt, yy, rtol, atol)
        if inside is None:
            raise DomainViolation(sistema, k, tt)
        return sistema.rhs(tt, inside)

    h = min(max_step, t_final - t)
    solver = None
    while t < t_final and h >= h_min:
        try:
            if solver is None:
                solver = METODOS[metodo](rhs, t, y, t_final, rtol=rtol, atol=atol, max_step=h, first_step=min(h, t_final - t))
            solver.step()
            if solver.status == 'failed':
                return None
            rhs(solver.t, solver.y)
        except Exception:  # noqa: BLE001 - outside the tolerance or not evaluable there: a smaller step, then the stop stands
            solver, h = None, h / 4
            continue
        segments.append((t, solver.t, _dense(sistema, solver.dense_output())))
        t, y = solver.t, solver.y.copy()
        if not _fuera(sistema, t, y):
            # Strictly inward: a state that only rests on its bound keeps the stop.
            if sistema.dominio(t + h_min, y + h_min * np.asarray(sistema.rhs(t, y)))[k] > sistema.dominio(t, y)[k]:
                return segments, t, y
    return None


def _read(sistema, segment, t, rtol, atol):
    """State of an accepted segment at `t`, moved inside within the declared tolerance, or None.

    After a tangent zero even the start of a segment may lie slightly outside its domain."""
    dense = segment[2]
    return _within_tolerance(sistema, t, getattr(dense, 'raw', dense)(t), rtol, atol)


def _stop_inside(sistema, tray, index, requested, rtol, atol):
    """Stop a trajectory where the dense output of segment `index` leaves its domain before `requested`."""
    while index and _read(sistema, tray.tramos[index], tray.tramos[index][0], rtol, atol) is None:
        index -= 1
        requested = tray.tramos[index][1]
    segment = start, end, dense = tray.tramos[index]
    raw = getattr(dense, 'raw', dense)
    if _fuera(sistema, start, raw(start)):
        def outside(t):
            return _read(sistema, segment, t, rtol, atol) is None
    else:
        def outside(t):
            return bool(_fuera(sistema, t, raw(t)))
    lo, hi = start, min(requested, end)
    for _ in range(200):
        m = 0.5 * (lo + hi)
        if hi - lo <= 1e-14 * max(1.0, abs(hi)) or not lo < m < hi:
            break
        lo, hi = (lo, m) if outside(m) else (m, hi)
    tray.tramos = tray.tramos[:index] + ([(start, lo, dense)] if lo > start else [])
    tray.t_fin, tray.y_fin = lo, _read(sistema, segment, lo, rtol, atol)
    tray.eventos = [event for event in tray.eventos if event[1] <= lo]
    tray.event_contexts = {t: v for t, v in tray.event_contexts.items() if t <= lo}
    tray.detenida = DomainViolation(sistema, (_fuera(sistema, hi, raw(hi)) or [0])[0], lo, end - start)
    tray.eventos.append((tray.detenida.codigo, lo, None, None, tray.detenida.mensaje))
    return tray.detenida


def _detener_dominio(sistema, tray, k, t):
    nombre = sistema.describir_dominio(k) if hasattr(sistema, "describir_dominio") else f"variable {k}"
    tray.detenida = _domain_stop(sistema, k, t) or \
        Detencion("agotamiento", f"{nombre} would leave its nonnegative domain at t = {t:.12g}: the trajectory stops before it")
    tray.detenida.index = k
    tray.eventos.append((tray.detenida.codigo, t, None, None, tray.detenida.mensaje))


def integrar(sistema, y0, t_final, rtol=1e-8, atol=1e-10, max_step=np.inf, h_min=1e-10, max_pasos=200000,
             metodo="RK45", *, start_time=0.0, horizon=None):
    """Integrate from `start_time` to `t_final`: drains `pasos` and returns the trajectory.

    `horizon` is the full run length that sets the probe and margin scales (default `t_final`), so a stretch of
    a longer run passes the whole horizon and its numerics do not depend on where the stretch ends."""
    generator = pasos(sistema, y0, t_final, rtol, atol, max_step, h_min, max_pasos, metodo,
                      start_time=start_time, horizon=horizon)
    try:
        while True:
            next(generator)
    except StopIteration as stop:
        return stop.value


def pasos(sistema, y0, t_final, rtol=1e-8, atol=1e-10, max_step=np.inf, h_min=1e-10, max_pasos=200000,
          metodo="RK45", *, start_time=0.0, horizon=None):
    """Step generator. Yields the live `Trayectoria` before each step attempt and once more when the step loop
    has ended (its stop, if any, already set); its accepted segments always end at the last accepted time, so a
    driver may stop at any yield. It owns its admission state and returns the trajectory, which is what
    draining it (`integrar`) gives."""
    return _scoped(_Admission(), _pasos(sistema, y0, t_final, rtol, atol, max_step, h_min, max_pasos, metodo,
                                        start_time, t_final if horizon is None else horizon))


def _pasos(sistema, y0, t_final, rtol, atol, max_step, h_min, max_pasos, metodo, start_time, horizon):
    """Retain the accepted prefix if a system-classified failure escapes a probe/restart."""
    tray = Trayectoria(t_fin=start_time, y_fin=np.array(y0, dtype=float))

    restarts = 0

    def refine(index, requested, failure):
        nonlocal restarts
        start, end, dense = tray.tramos[index]
        value = _within_tolerance(sistema, requested, getattr(dense, 'raw', dense)(min(requested, end)), rtol, atol)
        if value is not None:
            return value
        step = (end-start)/2
        initial = _read(sistema, tray.tramos[index], start, rtol, atol)
        if initial is None or restarts >= REFINE_LIMIT or step < h_min or start + step == start:
            raise _stop_inside(sistema, tray, index, requested, rtol, atol)
        restarts += 1
        # A changed endpoint invalidates every later step and event. Rebuild the
        # entire suffix, rather than joining incompatible states.
        try:
            replacement = integrar(sistema, initial, t_final, rtol, atol, min(max_step, step),
                                   h_min, max_pasos, metodo, start_time=start, horizon=horizon)
        except (ArithmeticError, ValueError, Detencion) as error:
            # The restart cannot begin: the computed trajectory is kept up to the crossing.
            raise _stop_inside(sistema, tray, index, requested, rtol, atol) from error
        old_prefix = tray.tramos[:index]
        tray.tramos = old_prefix + replacement.tramos
        tray.eventos = [event for event in tray.eventos if event[1] <= start] + replacement.eventos
        tray.event_contexts = {t: v for t, v in tray.event_contexts.items() if t <= start}
        tray.event_contexts.update(replacement.event_contexts)
        tray.interior.update(replacement.interior)
        tray.t_fin, tray.y_fin, tray.detenida = replacement.t_fin, replacement.y_fin, replacement.detenida
        tray.pasos = index + replacement.pasos
        tray.rechazos += replacement.rechazos + 1
        if requested > tray.t_fin and tray.detenida is not None:
            raise DomainViolation(sistema, failure.index, tray.t_fin, step)
        return tray.y(requested)

    def keep_accepted():
        if tray.tramos:
            _, tray.t_fin, dense = tray.tramos[-1]
            state = _read(sistema, tray.tramos[-1], tray.t_fin, rtol, atol)
            tray.y_fin = np.array(getattr(dense, 'raw', dense)(tray.t_fin), dtype=float) if state is None else state

    tray._refine = refine
    passed = None
    try:
        yield from _integrar(sistema, y0, t_final, rtol, atol, max_step, h_min, max_pasos, metodo, tray, start_time, horizon)
        while getattr(sistema, 'passes_tangent_zero', False) and hasattr(tray.detenida, 'index') and tray.pasos < max_pasos:
            passed = _past_tangent(sistema, tray, t_final, rtol, atol, max_step, h_min, metodo)
            if passed is None:
                break
            segments, tray.t_fin, tray.y_fin = passed
            tray.tramos.extend(segments)
            tray.pasos += len(segments)
            tray.detenida = None
            tray.eventos.pop()
            if tray.t_fin < t_final:
                yield from _integrar(sistema, tray.y_fin, t_final, rtol, atol, max_step, h_min, max_pasos, metodo, tray, tray.t_fin, horizon)
    except DomainViolation as error:
        keep_accepted()
        tray.detenida = DomainViolation(sistema, error.index, tray.t_fin, abs(error.time-tray.t_fin))
        tray.eventos.append((tray.detenida.codigo, tray.t_fin, None, None, tray.detenida.mensaje))
    except Exception as error:
        stop = sistema.stop_from_exception(error) if hasattr(sistema, 'stop_from_exception') else None
        if stop is None and passed is not None and isinstance(error, (ArithmeticError, ValueError)):
            # The run already had a stop with its trajectory; continuing past it must not lose them.
            stop = Detencion('no_convergente', f'the run cannot continue: {error}')
        if stop is None:
            raise
        keep_accepted()
        tray.eventos = [event for event in tray.eventos if event[1] <= tray.t_fin]
        tray.detenida = stop
        tray.eventos.append((stop.codigo, tray.t_fin, None, None, stop.mensaje))
    return tray


def _reintegrate(sistema, t0, y0, t1, rtol, atol, max_step, metodo):
    """Integrate from (t0, y0) to t1; (segments, y at t1). Nothing is published."""
    sub = _rk(sistema, t0, y0, t1, rtol, atol, max_step, metodo)
    segments = []
    while sub.status == "running":
        t_s = sub.t
        sub.step()
        if sub.status == 'failed':
            raise Detencion('no_convergente', 'Event reintegration failed.')
        segments.append((t_s, sub.t, _dense(sistema, sub.dense_output())))
    return segments, np.array(sub.y, dtype=float)


def _refine_change(sistema, firma, segments, lo, hi, y_hi, rtol, atol, max_step, metodo):
    """Opt-in (`sistema.refine_signature_events`): place a located signature change on the integrated path.

    The bracket [lo, hi] comes from bisection on one accepted step's interpolant. Over a long step its
    error can put `hi` measurably past the crossing of the integrated trajectory, while the RHS stays on
    the old branch up to `hi` (Demo 0.3 C6-R1). Here every candidate time is the endpoint of a fresh
    integration from one grid point of the reintegration (`segments`, from t_a to `hi`), so the change is
    bracketed on states held to the solver's own tolerance, down to 1e-12 relative in time. Returns
    (hi, y at hi, segments from t_a to hi); `hi` only moves to points whose signature has changed.
    """
    # Base: the last reintegration grid point at or before lo that still carries the old signature.
    j = 0
    for k, (t_s, _, dense) in enumerate(segments):
        if t_s > lo:
            break
        if _event_state(sistema, t_s, dense(t_s))[0] == firma:
            j = k
    t_b, _, dense_b = segments[j]
    y_b = np.array(dense_b(t_b), dtype=float)
    prefix, tail = segments[:j], segments[j:]
    if lo > t_b:
        _, y_lo = _reintegrate(sistema, t_b, y_b, lo, rtol, atol, max_step, metodo)
        if _event_state(sistema, lo, y_lo)[0] != firma:
            lo = t_b
    else:
        lo = t_b
    for _ in range(200):
        if hi - lo <= 1e-12 * max(1.0, abs(hi)):
            break
        m = 0.5 * (lo + hi)
        if not lo < m < hi:
            break
        segs, y_m = _reintegrate(sistema, t_b, y_b, m, rtol, atol, max_step, metodo)
        if _event_state(sistema, m, y_m)[0] == firma:
            lo = m
        else:
            hi, y_hi, tail = m, y_m, segs
    return hi, y_hi, prefix + tail


def _integrar(sistema, y0, t_final, rtol, atol, max_step, h_min, max_pasos, metodo, tray, start_time=0.0, horizon=None):
    horizon = t_final if horizon is None else horizon
    if metodo not in METODOS:
        raise ValueError(f"método no admitido: {metodo}")
    t, y = float(start_time), np.array(y0, dtype=float)
    if _fuera(sistema, t, y):
        raise ValueError('Initial state is outside its declared domain.')
    if hasattr(sistema, "validate_accepted"):
        sistema.validate_accepted(t, y)
    try:
        firma, initial_margins = _event_state(sistema, t, y)
    except Detencion as d:
        tray.detenida, tray.t_fin, tray.y_fin = d, t, y
        tray.eventos.append((d.codigo, t, None, None, d.mensaje))
        return tray
    if hasattr(sistema, "dominio"):
        d0 = sistema.dominio(t, y)
        if any(v < 0 for v in d0):
            raise ValueError("estado inicial fuera de dominio")
        nulos = [k for k, v in enumerate(d0) if v == 0]
        if nulos:
            f0 = np.asarray(sistema.rhs(t, y), dtype=float)
            h = 1e-7 * max(horizon, 1e-300)
            d1 = sistema.dominio(t + h, y + h * f0)
            for k in nulos:
                if d1[k] < 0:
                    _detener_dominio(sistema, tray, k, t)
                    tray.t_fin, tray.y_fin = t, y
                    return tray
    _admit_bound_states(sistema, t, y, horizon)
    paso_max = max_step
    margin_min_step = max(h_min, MARGIN_MIN_STEP*horizon)
    current_margins = initial_margins
    lowest = {}
    for found in tray.interior.values():
        for index, (value, _) in found.items():
            lowest[index] = min(value, lowest.get(index, np.inf))
    r = _rk(sistema, t, y, t_final, rtol, atol, paso_max, metodo)
    while r.status == "running" and tray.pasos < max_pasos:
        yield tray
        t_a, y_a = r.t, r.y.copy()
        _admit_bound_states(sistema, t_a, y_a, horizon)
        try:
            r.step()
        except Detencion as d:
            # A trial stage can lie beyond a physical stop (e.g. a withdrawn phase already exhausted) while the
            # accepted point t_a is far before it. Shorten the step, as for any failed stage evaluation, so the
            # stop is located to within h_min instead of being published at the last accepted point.
            h_try = getattr(r, "h_abs", None)
            h_try = min(paso_max, h_try if h_try is not None and np.isfinite(h_try) and h_try > 0 else t_final)
            if h_try / 4 >= h_min:
                tray.rechazos += 1
                paso_max = h_try / 4
                r = _rk(sistema, t_a, y_a, t_final, rtol, atol, paso_max, metodo, first_step=paso_max)
                continue
            if isinstance(d, DomainViolation):
                d = DomainViolation(sistema, d.index, t_a, h_try)
            tray.detenida = d
            tray.eventos.append((d.codigo, t_a, firma, None, d.mensaje))
            tray.t_fin, tray.y_fin = t_a, y_a
            return tray
        except Exception as e:          # noqa: BLE001 - una etapa fuera de dominio: paso menor
            tray.rechazos += 1
            step_size = r.step_size
            paso_max = min(paso_max, max(step_size if step_size is not None and np.isfinite(step_size) else r.h_abs, h_min)) / 4
            if paso_max < h_min:
                tray.detenida = Detencion("no_convergente", f"an evaluation fails with step {paso_max:.3g}: {e}")
                tray.eventos.append(("no_convergente", t_a, firma, None, str(e)))
                tray.t_fin, tray.y_fin = t_a, y_a
                return tray
            r = _rk(sistema, t_a, y_a, t_final, rtol, atol, paso_max, metodo, first_step=paso_max)
            continue
        if r.status == "failed":
            tray.detenida = Detencion("no_convergente", "the integrator could not advance")
            break
        # Check the accepted endpoint before any model validation or event call.
        if _fuera(sistema, r.t, r.y):
            tray.rechazos += 1
            paso_max = (r.t - t_a) / 4
            if paso_max < h_min:
                k = _fuera(sistema, r.t, r.y)[0]
                tray.detenida = DomainViolation(sistema, k, t_a, r.t - t_a)
                tray.eventos.append((tray.detenida.codigo, t_a, firma, None, tray.detenida.mensaje))
                tray.t_fin, tray.y_fin = t_a, y_a
                return tray
            r = _rk(sistema, t_a, y_a, t_final, rtol, atol, paso_max, metodo, first_step=paso_max)
            continue
        if hasattr(sistema, "validate_accepted"):
            sistema.validate_accepted(r.t, r.y)
        tray.pasos += 1
        paso_max = max_step
        if hasattr(sistema, 'dominio'):
            margins = sistema.dominio(r.t, r.y)
            zeros = [k for k, value in enumerate(margins) if value == 0]
            if zeros:
                rate = np.asarray(sistema.rhs(r.t, r.y), dtype=float)
                probe_h = 1e-7 * max(horizon, 1e-300)
                predicted = sistema.dominio(r.t + probe_h, r.y + probe_h * rate)
                outward = next((k for k in zeros if predicted[k] < 0), None)
                if outward is not None:
                    tray.tramos.append((t_a, r.t, _dense(sistema, r.dense_output())))
                    tray.t_fin, tray.y_fin = r.t, r.y.copy()
                    _detener_dominio(sistema, tray, outward, r.t)
                    return tray
        fuera = _fuera(sistema, r.t, r.y)
        if fuera:
            # Primer instante en que algún valor de dominio se vuelve negativo.
            d = r.dense_output()
            lo, hi = t_a, r.t
            for _ in range(200):
                if hi - lo <= 1e-14 * max(1.0, abs(hi)):
                    break
                m = 0.5 * (lo + hi)
                if _fuera(sistema, m, d(m)):
                    hi = m
                else:
                    lo = m
            k = _fuera(sistema, hi, d(hi))
            tray.tramos.append((t_a, lo, _dense(sistema, d)))
            tray.t_fin, tray.y_fin = lo, d(lo)
            _detener_dominio(sistema, tray, (k or fuera)[0], lo)
            return tray
        try:
            dense = _dense(sistema, r.dense_output())
            checks = [t_a+(r.t-t_a)*k/4 for k in (1, 2, 3, 4)] if hasattr(sistema, 'event_state') else [r.t]
            samples = [(t_a, current_margins)]
            changed_at, seen = None, {}
            for probe in checks:
                nueva, margins = _event_state(sistema, probe, r.y if probe == r.t else dense(probe), seen)
                if nueva != firma:
                    changed_at = probe
                    break
                samples.append((probe, margins))
            found = _interior(sistema, (t_a, r.t, dense), lowest, rtol, atol, seen) if changed_at is None else {}
        except DomainViolation as d:
            tray.rechazos += 1
            paso_max = (r.t - t_a) / 4
            if paso_max < h_min:
                tray.detenida = DomainViolation(sistema, d.index, t_a, r.t-t_a)
                tray.eventos.append((tray.detenida.codigo, t_a, firma, None, tray.detenida.mensaje))
                tray.t_fin, tray.y_fin = t_a, y_a
                return tray
            r = _rk(sistema, t_a, y_a, t_final, rtol, atol, paso_max, metodo, first_step=paso_max)
            continue
        except Detencion as d:
            tray.detenida = d
            tray.eventos.append((d.codigo, r.t, firma, None, d.mensaje))
            tray.tramos.append((t_a, r.t, _dense(sistema, r.dense_output())))
            tray.t_fin, tray.y_fin = r.t, r.y.copy()
            return tray
        if changed_at is None:
            if _falling_margin(samples) and r.t-t_a > margin_min_step:
                tray.rechazos += 1
                paso_max = max((r.t-t_a)/4, margin_min_step)
                r = _rk(sistema, t_a, y_a, t_final, rtol, atol, paso_max, metodo)
                continue
            tray.tramos.append((t_a, r.t, _dense(sistema, r.dense_output())))
            _keep_interior(tray, (t_a, r.t), found, lowest)
            current_margins = samples[-1][1]
            if len(samples) > 1:
                paso_max = _margin_step(samples[-2], samples[-1], max_step, margin_min_step)
                r.max_step = min(max_step, paso_max)
            continue
        # Cambio de régimen dentro del paso: bisección sobre la salida densa.
        d = _dense(sistema, r.dense_output())
        # Bracket the first changed interior check, not the entire accepted
        # step: a closed regime window may already have ended at r.t.
        try:
            lo, hi = samples[-1][0], changed_at
            for _ in range(200):
                if hi - lo <= 1e-12 * max(1.0, abs(hi)):
                    break
                m = 0.5 * (lo + hi)
                if _event_state(sistema, m, d(m))[0] == firma:
                    lo = m
                else:
                    hi = m
            # Keep reintegration segments private until the event is verified.
            sub = _rk(sistema, t_a, y_a, hi, rtol, atol, max_step, metodo)
            pending = []
            while sub.status == "running":
                t_s = sub.t
                sub.step()
                if sub.status == 'failed':
                    raise Detencion('no_convergente', 'Event reintegration failed.')
                pending.append((t_s, sub.t, _dense(sistema, sub.dense_output())))
            y_e = sub.y.copy()
            nueva, next_margins = _event_state(sistema, hi, y_e)
            if nueva != firma and getattr(sistema, 'refine_signature_events', False):
                hi, y_e, pending = _refine_change(sistema, firma, pending, lo, hi, y_e, rtol, atol, max_step, metodo)
                nueva, next_margins = _event_state(sistema, hi, y_e)
            interior = [_interior(sistema, segment, lowest, rtol, atol) for segment in pending] if nueva != firma else []
        except DomainViolation as error:
            tray.rechazos += 1
            attempted = r.t - t_a
            paso_max = attempted / 4
            if paso_max < h_min or t_a + paso_max == t_a:
                tray.detenida = DomainViolation(sistema, error.index, t_a, attempted)
                tray.eventos.append((tray.detenida.codigo, t_a, firma, None, tray.detenida.mensaje))
                tray.t_fin, tray.y_fin = t_a, y_a
                return tray
            r = _rk(sistema, t_a, y_a, t_final, rtol, atol, paso_max, metodo, first_step=paso_max)
            continue
        if nueva == firma:
            # Reintegrated dynamics can move the crossing relative to dense
            # output. Retry without publishing a fictitious no-change event.
            tray.rechazos += 1
            r = _rk(sistema, t_a, y_a, t_final, rtol, atol, max((hi-t_a)/4, h_min), metodo)
            current_margins = _event_state(sistema, t_a, y_a)[1]
            continue
        tray.tramos.extend(pending)
        for segment, found in zip(pending, interior):
            _keep_interior(tray, segment, found, lowest)
        current_margins = next_margins
        tray.eventos.append(("cambio_firma", hi, firma, nueva, ""))
        if hasattr(sistema, 'capture_event_context'):
            tray.event_contexts[hi] = sistema.capture_event_context(hi, y_e)
        motivo = sistema.admite(nueva) if hasattr(sistema, "admite") else None
        if motivo:
            tray.detenida = Detencion("politica_incumplida", motivo)
            tray.eventos.append(("politica_incumplida", hi, nueva, None, motivo))
            tray.t_fin, tray.y_fin = hi, y_e
            return tray
        firma = nueva
        r = _rk(sistema, hi, y_e, t_final, rtol, atol, max_step, metodo)
    if tray.detenida is None and r.status == "running":
        # The step budget ended the loop before t_final: a truncated run is a stop, never a completed one.
        tray.detenida = Detencion("max_pasos", f"The step budget max_pasos = {max_pasos} was exhausted at t = {r.t:.12g} "
                                  f"before reaching t = {t_final:.12g}; the trajectory is partial.")
        tray.eventos.append(("max_pasos", r.t, firma, None, tray.detenida.mensaje))
    tray.t_fin, tray.y_fin = r.t, r.y.copy()
    yield tray
    return tray
