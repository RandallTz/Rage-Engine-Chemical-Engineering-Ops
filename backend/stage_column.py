"""Steady state of a column of equilibrium stages with a total condenser, from property functions given by the caller.

Reusable: it imports nothing of this project. It serves to start and to size a column; it is not where the result of a plant
comes from (that is the Engine, on the published units).

Stages are counted from the top, 1 to N. The last one is the reboiler. The condenser condenses everything, is not an
equilibrium stage and is not counted. All stages work at one pressure.

`properties` has, for a temperature T [K] and mole fractions x or y (arrays):
    ln_k(T, x)       logarithm of the equilibrium ratios y/x
    liquid(T, x)     molar enthalpy of the liquid [J/mol]
    vapour(T, y)     molar enthalpy of the vapour [J/mol]
    bubble(x)        bubble temperature [K]
Flows are in mol/s, heat in W.
"""
from dataclasses import dataclass, field, replace

import math

import numpy as np


class ColumnError(ValueError):
    """No steady state, with a stable `code`: dry_top, dry_bottom, infeasible or not_found."""
    def __init__(self, code, message, **detail):
        super().__init__(message)
        self.code, self.detail = code, detail


@dataclass(frozen=True)
class Column:
    stages: int
    feed_stage: int
    feed: np.ndarray            # mol/s of each component
    feed_enthalpy: float        # W, that of the whole feed
    reflux_ratio: float         # reflux / distillate
    subcooling: float = 0.      # K below the bubble temperature of the distillate


@dataclass(frozen=True)
class Profile:
    T: np.ndarray
    liquid: np.ndarray          # (stage, component) mol/s that leave
    vapour: np.ndarray
    distillate: np.ndarray      # mol/s of each component
    reflux_temperature: float
    condenser_heat: float       # W into the condenser: negative
    reboiler_heat: float
    residual: float
    evidence: dict = field(default_factory=dict)

    @property
    def x(self):
        return self.liquid / self.liquid.sum(axis=1, keepdims=True)

    @property
    def y(self):
        return self.vapour / self.vapour.sum(axis=1, keepdims=True)

    @property
    def bottoms(self):
        return self.liquid[-1]

    @property
    def reflux(self):
        return self.vapour[0] - self.distillate


class _Equations:
    """Component balances, equilibrium and energy of each stage, in component flows (Naphtali and Sandholm).

    The unknowns of a stage are its liquid flows, its vapour flows and its temperature. The energy balance of the reboiler gives its heat;
    in its place stands the specification: weights @ distillate = amount, or the reboiler heat itself."""
    def __init__(self, column, properties, amount=None, weights=None, heat=None):
        self.column, self.p = column, properties
        self.n, self.c = column.stages, len(column.feed)
        self.amount, self.heat = amount, heat
        self.weights = np.ones(self.c) if weights is None else np.asarray(weights, float)
        self.part = 1. / (1. + column.reflux_ratio)
        self.total = float(np.sum(column.feed))
        self.scale = 3e4 * self.total
        self.known = {}

    def keep(self, key, make):
        """A property already calculated: most of them repeat while a derivative is taken."""
        if key not in self.known:
            if len(self.known) > 20000:
                self.known.clear()
            self.known[key] = make()
        return self.known[key]

    def split(self, u):
        rows = u.reshape(self.n, 2 * self.c + 1)
        return rows[:, :self.c], rows[:, self.c:2 * self.c], rows[:, -1]

    def top(self, v):
        """(reflux of each component, its enthalpy flow, its temperature)"""
        reflux = v[0] * (1. - self.part)
        x = v[0] / v[0].sum()
        T = self.keep(('b', x.tobytes()), lambda: self.p.bubble(x)) - self.column.subcooling
        return reflux, reflux.sum() * self.keep(('r', x.tobytes()), lambda: self.p.liquid(T, x)), T

    def heats(self, l, v, T):
        """Enthalpy flows of the liquid and of the vapour that leave each stage."""
        def flow(kind, enthalpy, n, t):
            whole = n.sum()
            return self.keep((kind, t, n.tobytes()), lambda: whole * enthalpy(t, n / whole))
        return ([flow('l', self.p.liquid, l[j], float(T[j])) for j in range(self.n)],
                [flow('v', self.p.vapour, v[j], float(T[j])) for j in range(self.n)])

    def rising(self, l, T):
        """x K of the liquid of one stage."""
        x = l / l.sum()
        return self.keep(('k', T, l.tobytes()), lambda: np.exp(self.p.ln_k(T, x)) * x)

    def reboiler(self, l, v, HL, HV):
        above = HL[-2] if self.n > 1 else 0.
        return HL[-1] + HV[-1] - above - (self.column.feed_enthalpy if self.column.feed_stage == self.n else 0.)

    def residual(self, u):
        l, v, T = self.split(u)
        reflux, h_reflux, _ = self.top(v)
        HL, HV = self.heats(l, v, T)
        out = np.empty_like(u).reshape(self.n, 2 * self.c + 1)
        zero = np.zeros(self.c)
        for j in range(self.n):
            fed = j == self.column.feed_stage - 1
            above, h_above = (l[j - 1], HL[j - 1]) if j else (reflux, h_reflux)
            below, h_below = (v[j + 1], HV[j + 1]) if j < self.n - 1 else (zero, 0.)
            out[j, :self.c] = (above + below + (self.column.feed if fed else 0.) - l[j] - v[j]) / self.total
            out[j, self.c:2 * self.c] = (self.rising(l[j], float(T[j])) * v[j].sum() - v[j]) / self.total
            out[j, -1] = (h_above + h_below + (self.column.feed_enthalpy if fed else 0.) - HL[j] - HV[j]) / self.scale
        if self.heat is not None:
            out[-1, -1] += self.heat / self.scale
        else:
            out[-1, -1] = (self.part * float(self.weights @ v[0]) - self.amount) / (self.total * self.weights.max())
        return out.ravel()

    def jacobian(self, u, base):
        """Finite differences: a stage meets only its neighbours, so every third stage is changed together."""
        m = 2 * self.c + 1
        J = np.zeros((len(u), len(u)))
        for k in range(m):
            for colour in range(3):
                stages = np.arange(colour, self.n, 3)
                moved = u.copy()
                at = stages * m + k
                step = 1e-4 if k == m - 1 else 1e-7 * np.maximum(np.abs(u[at]), 1e-9 * self.total)
                moved[at] += step
                change = (self.residual(moved) - base).reshape(self.n, m)
                step = np.broadcast_to(step, at.shape)
                for s, h, column in zip(stages, step, at):
                    for row in range(max(0, s - 1), min(self.n, s + 2)):
                        J[row * m:(row + 1) * m, column] = change[row] / h
        if self.heat is None and self.n > 2:        # the specification of the last row reads the first stage
            J[-1, :] = 0.
            J[-1, self.c:2 * self.c] = self.part * self.weights / (self.total * self.weights.max())
        return J


def _solve(equations, u, pace=1., tolerance=1e-11, rounds=90):
    """(unknowns, largest residual, steps) or None. Newton on the stages with a holdup that follows time: the pace grows as the residual falls,
    so it begins as a column that fills and ends as Newton on the steady state. With a very long pace it is Newton from the first step."""
    m, c = 2 * equations.c + 1, equations.c
    held = np.concatenate([np.arange(j * m, j * m + c) for j in range(equations.n)])
    flows = np.ones(len(u), bool)
    flows[m - 1::m] = False
    try:
        r = equations.residual(u)
        size, best = np.max(np.abs(r)), None
        for turn in range(rounds):
            if best is None or size < best[1]:
                best = u, size, turn
            elif best[1] < 1e-9:         # the rounding of the properties allows no better
                return best
            if size < tolerance:
                return best
            J = equations.jacobian(u, r)
            J[held, held] -= 1. / (pace * equations.total)
            d = np.linalg.solve(J, -r)
            # Flows stay positive: a step takes at most nine tenths of any of them. Temperatures move at most 15 K.
            down = flows & (d < 0)
            reach = min(1., 15. / max(np.max(np.abs(d[~flows])), 1e-30))
            taken = np.max(-d[down] / u[down]) if np.any(down) else 0.
            if reach * taken > 0.9:
                reach = 0.9 / taken
            u = u + reach * d
            r = equations.residual(u)
            new = np.max(np.abs(r))
            if not np.isfinite(new):
                return None
            pace = min(pace * max(2., size / new), 1e12) if reach > 0.5 and new > 0 else pace if reach > 0.1 else pace / 2.
            size = new
    except (ValueError, ArithmeticError, TypeError, np.linalg.LinAlgError):
        pass
    return None


def _start(column, properties, distillate, sweeps=10):
    """Constant molar flows, then compositions and bubble temperatures one after the other."""
    n, F, R = column.stages, float(np.sum(column.feed)), column.reflux_ratio
    c, z = len(column.feed), column.feed / F
    V = np.full(n, (R + 1.) * distillate)
    L = np.array([R * distillate + (F if j >= column.feed_stage - 1 else 0.) for j in range(n)])
    L[-1] = F - distillate
    T = np.full(n, properties.bubble(z))
    X = np.tile(z, (n, 1))
    part = R / (1. + R)
    for _ in range(sweeps):
        K = np.array([np.exp(properties.ln_k(T[j], X[j])) for j in range(n)])
        new = np.empty_like(X)
        for i in range(c):
            A = np.zeros((n, n))
            b = np.zeros(n)
            b[column.feed_stage - 1] = column.feed[i]
            for j in range(n):
                A[j, j] = L[j] + V[j] * K[j, i] * (1. - part if j == 0 else 1.)
                if j:
                    A[j, j - 1] = -L[j - 1]
                if j < n - 1:
                    A[j, j + 1] = -V[j + 1] * K[j + 1, i]
            new[:, i] = np.linalg.solve(A, b)
        new = np.maximum(new, 1e-30)
        new /= new.sum(axis=1, keepdims=True)
        change = np.max(np.abs(new - X))
        X = 0.5 * X + 0.5 * new
        T = np.array([properties.bubble(x) for x in X])
        if change < 1e-3:
            break
    K = np.array([np.exp(properties.ln_k(T[j], X[j])) for j in range(n)])
    Y = K * X
    Y /= Y.sum(axis=1, keepdims=True)
    return np.column_stack([L[:, None] * X, V[:, None] * Y, T]).ravel()


def _profile(equations, found):
    u, size, rounds = found
    l, v, T = equations.split(u)
    reflux, h_reflux, T_reflux = equations.top(v)
    HL, HV = equations.heats(l, v, T)
    whole = h_reflux / (1. - equations.part) if equations.column.reflux_ratio > 0 else 0.
    return Profile(T.copy(), l.copy(), v.copy(), equations.part * v[0], T_reflux, float(whole - HV[0]), float(equations.reboiler(l, v, HL, HV)),
                   float(size), {'iterations': rounds})


def _unknowns(profile):
    return np.column_stack([profile.liquid, profile.vapour, profile.T]).ravel()


def with_distillate(column, properties, amount, weights=None, near=None):
    """The column that takes `weights @ distillate = amount` off the top; without weights, `amount` is in mol/s.

    `near` is a profile of a similar column, where the search starts."""
    weights = np.ones(len(column.feed)) if weights is None else np.asarray(weights, float)
    whole = float(weights @ column.feed)
    if not 0 < amount < whole:
        raise ColumnError('infeasible', 'The distillate must be larger than zero and smaller than the feed.', feed=whole)
    equations = _Equations(column, properties, amount, weights)
    found = _solve(equations, _unknowns(near), 1e9, rounds=20) if near is not None else None
    if not found:
        F, c = float(np.sum(column.feed)), len(column.feed)
        moles = min(amount / whole, 0.98) * F
        if np.ptp(weights) == 0.:
            found = _solve(equations, _start(column, properties, moles))
        else:       # an amount in mass, or of one component: how many moles it is depends on the composition of the top
            for _ in range(6):
                u = _start(column, properties, moles)
                top = u[c:2 * c] / np.sum(u[c:2 * c])
                last, moles = moles, min(amount / max(float(weights @ top), 1e-9), 0.98 * F)
                if abs(moles - last) < 0.02 * last:
                    break
                moles = math.sqrt(moles * last)
            found = _solve(equations, _start(column, properties, moles))
    if not found and near is None and amount > 0.3 * whole:
        # A distillate close to the feed leaves almost none of the light component below: reach it from smaller ones.
        for share in np.linspace(0.3, amount / whole, 12):
            near = with_distillate(column, properties, share * whole, weights, near)
        return near
    if not found:
        raise ColumnError('not_found', 'No steady state of the column was found with these data.')
    return _profile(equations, found)


EDGE = 1e-3         # a distillate, or bottoms, of less than this share of the feed is taken as none


def with_reboiler_heat(column, properties, heat):
    """The column with a given heat in the reboiler. It is refused when no vapour reaches the top or no liquid leaves the bottom."""
    F, equations = float(np.sum(column.feed)), _Equations(column, properties, heat=heat)
    z = column.feed / F
    T = properties.bubble(z)
    boiling = properties.liquid(T, z)
    around = (1. + column.reflux_ratio) * F * (properties.vapour(T, z) - boiling)        # heat of a distillate as large as the feed, about
    low, high, profile = 0., 1., None
    trial = (heat + column.feed_enthalpy - F * boiling) / around
    if trial > 1.3:
        raise ColumnError('dry_bottom', 'The heat of the reboiler evaporates all the liquid that reaches it.', heat=heat, limit=around - column.feed_enthalpy + F * boiling)
    trial = min(max(trial, EDGE), 1. - EDGE)
    # The heat grows with the distillate, so a few columns of known distillate bring it near, and the last one is solved with the heat itself.
    for _ in range(30):
        try:
            profile = with_distillate(column, properties, trial * F, near=profile)
        except ColumnError:
            profile, trial = None, 0.5 * (trial + (low if trial > 0.5 else high))
            continue
        if profile.reboiler_heat > heat:
            high = trial
            if trial <= EDGE:
                raise ColumnError('dry_top', 'The heat of the reboiler does not bring enough vapour to the top of the column.', heat=heat, limit=profile.reboiler_heat)
        else:
            low = trial
            if trial >= 1. - EDGE:
                raise ColumnError('dry_bottom', 'The heat of the reboiler evaporates all the liquid that reaches it.', heat=heat, limit=profile.reboiler_heat)
        found = _solve(equations, _unknowns(profile), 1e9, rounds=15) if abs(heat - profile.reboiler_heat) < 0.1 * around else None
        if found:
            out = _profile(equations, found)
            if 0 < out.distillate.sum() < F:
                return out
        trial += (heat - profile.reboiler_heat) / around
        if not low < trial < high:
            trial = EDGE if low == 0. else 1. - EDGE if high == 1. else 0.5 * (low + high)
    raise ColumnError('not_found', 'No steady state of the column was found with these data.')


def azeotrope(properties, light=0):
    """The mole fraction of component `light` where a binary liquid boils without a change of composition, or None."""
    from scipy.optimize import brentq

    def difference(part):
        x = np.array([part, 1. - part] if light == 0 else [1. - part, part])
        ln_k = properties.ln_k(properties.bubble(x), x)
        return float(ln_k[light] - ln_k[1 - light])
    low, high = 1e-4, 1. - 1e-6
    return float(brentq(difference, low, high, xtol=1e-12)) if difference(low) > 0 > difference(high) else None


def distillate_for(purity, rich, begin, least, enough=lambda distillate: False):
    """(the largest distillate with that purity or None, the highest purity when it is lower and was found between two others, or None).

    `rich(distillate)` is the purity of any column whose feed may depend on its own products, or None without a steady state. As in
    `with_purity`, the purity rises with the distillate and then falls. `begin` is where to look first and `least` the smallest distillate.
    `enough(distillate)` tells that a larger one is of no interest: then the fall may not be seen, and the distillate is the largest one found on the way up."""
    from scipy.optimize import brentq, minimize_scalar
    known, step = {}, 1.3

    def at(amount):
        if amount not in known:
            known[amount] = rich(amount)
        return -1. if known[amount] is None else known[amount]

    class Met(Exception):
        pass
    for _ in range(5):
        if at(begin) >= 0. or begin < least:
            break
        begin /= 2.
    if at(begin) < 0.:
        return None, None
    # Up while the purity is enough or still rises; down only when it is not enough there.
    last, amount = begin, begin * step
    while not enough(last) and at(amount) >= 0. and (at(amount) >= purity or at(amount) > at(last)):
        last, amount = amount, amount * step
    last, amount = begin, begin / step
    while max(map(at, list(known))) < purity and last > least and at(amount) > at(last):
        last, amount = amount, max(amount / step, least)
    row = sorted(known)
    top = max(row, key=at)
    if at(top) < purity:
        place = row.index(top)
        if not 0 < place < len(row) - 1 or min(at(row[place - 1]), at(row[place + 1])) < 0.:
            return None, None

        def fall(s):
            value = at(math.exp(s))
            if value >= purity:
                raise Met
            return -value
        try:
            minimize_scalar(fall, bounds=(math.log(row[place - 1]), math.log(row[place + 1])), method='bounded', options={'xatol': 3e-3})
        except Met:
            pass
        top = max(known, key=at)
        if at(top) < purity:
            return None, at(top)
    top = low = max(a for a in known if at(a) >= purity)
    high = min((a for a in known if a > low), default=None)
    for _ in range(8):
        if high is None or at(high) >= 0.:
            break
        middle = 0.5 * (low + high)         # no steady state there: look for one with less distillate
        low, high = (middle, high) if at(middle) >= purity else (low, middle)
    if high is None or at(high) < 0.:
        # No fall was seen: the purity is met once on the way up, between two columns that are known.
        high = top
        while at(high) >= purity and high > least:
            low = max((a for a in known if a < high), default=max(high / step, least))
            if at(low) < purity:
                break
            high = low
        if not 0. <= at(low) < purity:
            return None, None

    def gap(amount):
        if at(amount) < 0.:
            raise ColumnError('not_found', 'No steady state of the column was found with these data.')
        return at(amount) - purity
    try:
        return float(brentq(gap, low, high, xtol=1e-10 * high, rtol=1e-10)), None
    except ColumnError:
        return None, None


def with_purity(column, properties, purity, light=0, near=None, least=0.):
    """The column whose distillate has the mole fraction `purity` of component `light`, with the most distillate that allows it.

    With given stages and reflux ratio the purity rises with the distillate, because the reflux rises too, and falls after a maximum. So the
    maximum is found first, and a purity below it can belong to two columns. The one with more distillate is returned; the other one is in
    `evidence['other']` when its distillate is at least `least` [mol/s]. A purity above the maximum is refused with that maximum in `best`."""
    from scipy.optimize import brentq, minimize_scalar
    F = float(np.sum(column.feed))
    z = float(column.feed[light] / F)
    if purity <= z:
        raise ColumnError('below_feed', 'The distillate is richer than the feed.', feed=z)
    known = {}

    def rich(share):
        if share not in known:
            solved = [s for s in known if known[s]]
            start = known[min(solved, key=lambda s: abs(math.log(s / share)))] if solved else near
            try:
                known[share] = with_distillate(column, properties, share * F, near=start)
            except ColumnError:
                known[share] = None
        return float(known[share].y[0, light]) if known[share] else -1.

    def crossing(a, b, tolerance):
        """The share between `a` and `b` that has the purity."""
        def gap(share):
            value = rich(share)
            if known[share] is None:
                raise ColumnError('not_found', 'No steady state of the column was found with these data.')
            return value - purity if abs(value - purity) > 1e-11 else 0.        # closer than that is the rounding of the balances
        share = brentq(gap, a, b, xtol=1e-13, rtol=tolerance)
        gap(share)
        return share
    whole = min(z / purity, 1. - EDGE)          # all of the light component in the distillate: no column has more distillate with this purity
    if rich(whole) >= purity:                   # to the rounding of the balances
        return known[whole]
    share, falls = whole, 0
    while rich(share) < purity and share > 1e-3 * whole and falls < 2:
        last, share = rich(share), 0.7 * share
        falls = falls + 1 if rich(share) < last else 0
    if rich(share) < purity:
        # Not met on the way: look around the richest one. With a purity out of reach the maximum can have more distillate than `whole`.
        share = whole
        while share < 1. - EDGE and rich(share) == max(map(rich, list(known))):
            share = min(share / 0.7, 1. - EDGE)
        row = sorted(s for s in known if known[s])
        if not row:
            raise ColumnError('not_found', 'No steady state of the column was found with these data.')
        at = row.index(max(row, key=rich))
        low, high = (math.log(row[min(max(k, 0), len(row) - 1)]) for k in (at - 1, at + 1))
        if high > low:
            minimize_scalar(lambda s: -rich(math.exp(s)), bounds=(low, high), method='bounded', options={'xatol': 1e-3})
        share = max((s for s in known if known[s]), key=rich)
        if rich(share) < purity:
            raise ColumnError('purity', 'The column cannot reach this purity with its stages and its reflux ratio.', best=rich(share),
                              distillate=float(known[share].distillate.sum()))
    above = min(s for s in known if s > share and known[s] and rich(s) < purity)
    found, other, least = known[crossing(share, above, 1e-13)], None, max(least / F, 1e-3 * whole)
    if least < share and rich(least) < purity and known[least]:
        other = known[crossing(least, share, 1e-9)]
    return replace(found, evidence={**found.evidence, 'other': other})
