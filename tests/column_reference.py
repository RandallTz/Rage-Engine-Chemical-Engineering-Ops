"""An independent ethanol-water column: the textbook MESH equations with a total condenser, written here and not taken from the Engine.

Modified Raoult's law y P = x gamma Psat exp(vL (P - Psat)/(R T)) with UNIFAC (Dortmund) implemented here from the published
group parameters, Wagner vapour pressures, ideal-gas heat capacities, the liquid enthalpy implied by the same vapour pressure
(h = g - T dg/dT) and the excess enthalpy -R T^2 sum x_i d ln gamma_i/dT. Only the coefficients of the pure substances are read
from core.mezclas_datos. The numbers of stages follow the plant: 1 at the top, the last one is the reboiler, the condenser apart.
"""
import numpy as np
from scipy.optimize import brentq, root

R = 8.31446261815324
T_REF = 298.15
ETHANOL, WATER = '64-17-5', '7732-18-5'
# Groups CH3, CH2, OH(p), H2O: main group, R_k, Q_k; ethanol 1-1-1-0, water 0-0-0-1.
GROUPS = ((1, 0.6325, 1.0608), (1, 0.6325, 0.7081), (5, 1.2302, 0.8927), (7, 1.7334, 2.4561))
NU = np.array([[1., 1., 1., 0.], [0., 0., 0., 1.]])
INTERACTION = {(1, 5): (2777.0, -4.674, 0.001551), (5, 1): (1606.0, -4.746, 0.0009181), (1, 7): (1391.3, -3.6156, 0.001144),
               (7, 1): (-17.253, 0.8389, 0.0009021), (5, 7): (-801.9, 3.824, -0.007514), (7, 5): (1460.0, -8.673, 0.01641)}
EXPONENTS = {'WagnerPoling': (1., 1.5, 2.5, 5.), 'WagnerMcGarry': (1., 1.5, 3., 6.)}


class Pure:
    def __init__(self, cas):
        from core.mezclas_datos import especie
        e = especie(cas)
        self.M, self.vL, self.cp, self.coefficients, self.exponents = e.M, e.vL, e.cp, e.psat, EXPONENTS[e.psat_forma]

    def ln_psat(self, T):
        *c, Tc, Pc = self.coefficients
        tau = 1 - T / Tc
        poly = sum(a * tau**n for a, n in zip(c, self.exponents))
        slope = -Tc / T**2 * poly - sum(a * n * tau**(n - 1) for a, n in zip(c, self.exponents)) / T
        return np.log(Pc) + Tc / T * poly, slope

    def h_gas(self, T):
        return R * sum(a * (T**(k + 1) - T_REF**(k + 1)) / (k + 1) for k, a in enumerate(self.cp))

    def h_liquid(self, T, P):
        lnp, slope = self.ln_psat(T)
        ps = np.exp(lnp)
        return self.h_gas(T) - R * T * T * slope + self.vL * (P - ps + T * ps * slope)

    def ratio(self, T, P):
        ps = np.exp(self.ln_psat(T)[0])
        return ps * np.exp(self.vL * (P - ps) / (R * T)) / P


PURE = Pure(ETHANOL), Pure(WATER)
MOLAR = np.array([p.M for p in PURE])
MAIN, RK, QK = [g[0] for g in GROUPS], np.array([g[1] for g in GROUPS]), np.array([g[2] for g in GROUPS])


def ln_gamma(T, x):
    """UNIFAC (Dortmund); x is the mole fraction of ethanol."""
    X = np.array([x, 1 - x])
    psi = np.ones((4, 4))
    for i, a in enumerate(MAIN):
        for j, b in enumerate(MAIN):
            if a != b:
                A, B, C = INTERACTION[a, b]
                psi[i, j] = np.exp(-(A + B * T + C * T * T) / T)
    r, q = NU @ RK, NU @ QK

    def group(counts):
        theta = QK * counts / (QK @ counts)
        S = theta @ psi
        return QK * (1 - np.log(S) - psi @ (theta / S))
    mixture = group(X @ NU)
    residual = np.array([NU[i] @ (mixture - group(NU[i])) for i in range(2)])
    V, Vp, F = r / (X @ r), r**.75 / (X @ r**.75), q / (X @ q)
    return 1 - Vp + np.log(Vp) - 5 * q * (1 - V / F + np.log(V / F)) + residual


def k_values(T, x, P):
    return np.array([p.ratio(T, P) for p in PURE]) * np.exp(ln_gamma(T, x))


def liquid(T, x, P):
    d = 1e-3
    slope = (ln_gamma(T + d, x) - ln_gamma(T - d, x)) / (2 * d)
    X = np.array([x, 1 - x])
    return X @ np.array([p.h_liquid(T, P) for p in PURE]) - R * T * T * (X @ slope)


def vapour(T, y):
    return y * PURE[0].h_gas(T) + (1 - y) * PURE[1].h_gas(T)


def bubble(x, P):
    return brentq(lambda T: k_values(T, x, P) @ np.array([x, 1 - x]) - 1, 300., 400., xtol=1e-12, rtol=1e-14)


def azeotrope(P):
    return brentq(lambda x: np.subtract(*np.log(k_values(bubble(x, P), x, P))), .5, .99, xtol=1e-12)


def column(n, nf, F, z, TF, reflux, P=101325., *, P_feed=None, distillate=None, duty=None, subcooling=.1, near=None):
    """F mol/s of a liquid with mole fraction z at TF and P_feed (that of the column when it is not given); `distillate` in kg/s or `duty` of the reboiler in W. `near`: the `state` of a similar column, to begin there."""
    hF = F * liquid(TF, z, P if P_feed is None else P_feed)
    amount = lambda y: distillate / (y * MOLAR[0] + (1 - y) * MOLAR[1])

    def profile(u):
        T, x, L, V = np.asarray(u[:4 * n]).reshape(n, 4).T
        K = np.array([k_values(t, xi, P) for t, xi in zip(T, x)])
        return T, x, L, V, K, K[:, 0] * x

    def residual(u):
        T, x, L, V, K, y = profile(u)
        hL, hV = np.array([liquid(t, xi, P) for t, xi in zip(T, x)]), np.array([vapour(t, yi) for t, yi in zip(T, y)])
        D, Q = V[0] / (1 + reflux), u[-1] * 1e5
        back = reflux * D, y[0], liquid(bubble(y[0], P) - subcooling, y[0], P)
        out = []
        for j in range(n):
            Lin, xin, hin = (L[j - 1], x[j - 1], hL[j - 1]) if j else back
            Vin, yin, gin = (V[j + 1], y[j + 1], hV[j + 1]) if j < n - 1 else (0., 0., 0.)
            f, heat = F * (j == nf - 1), hF * (j == nf - 1) + Q * (j == n - 1)
            out += [(Lin * xin + Vin * yin + f * z - L[j] * x[j] - V[j] * y[j]) / F, (Lin + Vin + f - L[j] - V[j]) / F,
                    (Lin * hin + Vin * gin + heat - L[j] * hL[j] - V[j] * hV[j]) / 4e4 / F, K[j, 0] * x[j] + K[j, 1] * (1 - x[j]) - 1]
        out.append(Q / duty - 1 if duty else D / amount(y[0]) - 1)
        return np.array(out)

    # A start from constant molar flows and boiling points, one sweep after another.
    D = amount(.6) if distillate else min(.9 * F * z, duty / 4.1e4 / (1 + reflux) / 1.3)
    x = np.full(n, z)
    for _ in range(40):
        T = np.array([bubble(min(max(xi, 1e-9), 1 - 1e-9), P) for xi in x])
        K = np.array([k_values(t, min(max(xi, 1e-9), 1 - 1e-9), P)[0] for t, xi in zip(T, x)])
        L = np.array([reflux * D + F * (j >= nf - 1) for j in range(n)]); L[-1] = F - D
        V = np.full(n, (1 + reflux) * D)
        A, b = np.zeros((n, n)), np.zeros(n)
        for j in range(n):
            A[j, j] = -(L[j] + V[j] * K[j])
            if j:
                A[j, j - 1] = L[j - 1]
            else:
                A[0, 0] += reflux * D * K[0]
            if j < n - 1:
                A[j, j + 1] = V[j + 1] * K[j + 1]
            b[j] = -F * z * (j == nf - 1)
        x = .5 * x + .5 * np.clip(np.linalg.solve(A, b), 1e-9, 1 - 1e-6)
        if distillate:
            D = min(amount(min(K[0] * x[0], 1.)), .98 * F)
    guess = np.append(np.column_stack([T, x, L, V]).ravel(), (duty or 4.1e4 * V[0] + 5e3 * F) / 1e5)
    found = root(residual, guess if near is None else near, method='hybr', options={'xtol': 1e-13, 'maxfev': 4000})
    norm = float(np.max(np.abs(residual(found.x))))
    if norm > 1e-9:
        raise ValueError(f'The reference was not solved: {norm:g}')
    T, x, L, V, K, y = profile(found.x)
    D = V[0] / (1 + reflux)
    weight = lambda v: v * MOLAR[0] + (1 - v) * MOLAR[1]
    top = bubble(y[0], P) - subcooling
    return dict(T=T, x=x, y=y, L=L * weight(x), V=V * weight(y), D=D * weight(y[0]), B=L[-1] * weight(x[-1]), xD=y[0], xB=x[-1], Treflux=top,
                reboiler=found.x[-1] * 1e5, condenser=V[0] * (liquid(top, y[0], P) - vapour(T[0], y[0])), residual=norm, state=found.x)
