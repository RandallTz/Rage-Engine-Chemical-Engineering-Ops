"""Independent 40-digit reference of the cubic EOS packages for the derived-execution tests (F8b).

Peng-Robinson is written from its textbook closed forms and PSRK from the independent mpmath class of
`test_psrk_mixture.py`; only the species parameters (T_c, P_c, omega, Mathias-Copeman and cp coefficients) are read from
the package. A state of a given phase set is solved from its own equations in (T, V^k, n^L), never from the package's
derivatives, and differentiated with central differences of 1e-12 relative step (error of order 1e-24).
"""

import mpmath as mp

R = None
T0 = 298.15


def _ideal(esp):
    """h_ig(T) of the Poling polynomial, integrated here from 298.15 K."""
    a = [mp.mpf(float(c)) for c in esp.cp]
    return lambda T: R * mp.fsum(c * (T ** (k + 1) - mp.mpf(T0) ** (k + 1)) / (k + 1) for k, c in enumerate(a))


class Reference:
    """One cubic EOS: P = nRT/(V - B) - A(T, n)/((V + d1 B)(V + d2 B)), with its closed-form ln f_i and H."""

    def __init__(self, package, digits=40):
        """package: a `PaqueteEOS`; only parameters are read from it."""
        global R
        mp.mp.dps = digits
        eos = package._eos(range(len(package.especies)))
        R = mp.mpf(8.314462618)
        self.nc = len(package.especies)
        self.h_ig = [_ideal(e) for e in eos.esp]
        self.psrk = package.id == 'psrk-unifac'
        if self.psrk:
            from test_psrk_mixture import MpPSRK
            self.model = MpPSRK(eos)
            mp.mp.dps = digits
            self.b = self.model.b
        else:
            self.Tc, self.Pc, w = ([mp.mpf(float(v)) for v in values] for values in (eos.Tc, eos.Pc, eos.omega))
            # Omega_a, Omega_b of Peng and Robinson from the closed-form critical root
            s2 = mp.sqrt(2)
            eta = 1 / (1 + mp.cbrt(4 - 2 * s2) + mp.cbrt(4 + 2 * s2))
            oa, ob = (40 * eta + 8) / (49 - 37 * eta), eta / (eta + 3)
            self.b = [ob * R * t / p for t, p in zip(self.Tc, self.Pc)]
            self.ac = [oa * (R * t) ** 2 / p for t, p in zip(self.Tc, self.Pc)]
            c = lambda *v: [mp.mpf(q) for q in v]
            low, high = c('0.37464', '1.54226', '-0.26992'), c('0.379642', '1.48503', '-0.164423', '0.016666')
            self.m = [mp.fsum(q * v ** k for k, q in enumerate(high if v > mp.mpf('0.491') else low)) for v in w]

    # --- one phase of amounts n and volume V --------------------------------------------------------------
    def phase(self, T, V, n):
        """(P, [ln f_i], H) of one phase, f_i in Pa."""
        N = mp.fsum(n)
        x = [v / N for v in n]
        B = mp.fsum(v * b for v, b in zip(n, self.b))
        ideal = mp.fsum(v * h(T) for v, h in zip(n, self.h_ig))
        if self.psrk:
            b, am, abar = self.model.mix(T, x)
            slope = mp.diff(lambda t: self.model.mix(t, x)[1], T, h=mp.mpf(10) ** -14)
            P = N * R * T / (V - B) - N * R * T * am * B / (V * (V + B))
            L = mp.log(1 + B / V)
            Z = P * V / (N * R * T)
            lnphi = [self.b[i] / b * (Z - 1) - mp.log(Z * (1 - B / V)) - abar[i] * L for i in range(self.nc)]
            H = ideal + P * V - N * R * T + N * R * T ** 2 * slope * L
        else:
            root = [mp.sqrt(a) * (1 + m * (1 - mp.sqrt(T / t))) for a, m, t in zip(self.ac, self.m, self.Tc)]
            droot = [-mp.sqrt(a) * m / (2 * mp.sqrt(T * t)) for a, m, t in zip(self.ac, self.m, self.Tc)]
            S, dS = mp.fsum(v * q for v, q in zip(n, root)), mp.fsum(v * q for v, q in zip(n, droot))
            D, dD, s2 = S ** 2, 2 * S * dS, mp.sqrt(2)
            P = N * R * T / (V - B) - D / (V ** 2 + 2 * V * B - B ** 2)
            L = mp.log((V + (1 + s2) * B) / (V + (1 - s2) * B)) / (2 * s2 * B)
            Z = P * V / (N * R * T)
            lnphi = [self.b[i] * N / B * (Z - 1) - mp.log(Z * (1 - B / V))
                     - D * L / (N * R * T) * (2 * root[i] * N / S - self.b[i] * N / B) for i in range(self.nc)]
            H = ideal + P * V - N * R * T + (T * dD - D) * L
        return P, [mp.log(q) + p + mp.log(P) for q, p in zip(x, lnphi)], H

    # --- a state of fixed phase set ---------------------------------------------------------------------------
    def solve(self, spec, a, b, n, state):
        """(T, P, V, H, U, [phase amounts], [n^L]) solving the closure from the start `state` (an EstadoMezcla)."""
        n = [mp.mpf(v) for v in n]
        a, b = mp.mpf(a), mp.mpf(b)
        two = len(state.fases) == 2
        volumes = [mp.mpf(float(f.n * f.v)) for f in state.fases]
        start = [mp.mpf(float(state.T))] + volumes
        if two:
            liquid = state.fases[1]
            start += [mp.mpf(float(liquid.n * v)) * m / mp.mpf(float(old)) for v, m, old in zip(liquid.x, n, state.n)]
        E = a if spec == 'UV' else b
        scale = abs(E) + R * 300 * mp.fsum(n)

        def parts(u):
            T = u[0]
            if not two:
                return T, [self.phase(T, u[1], n)], [u[1]]
            nL = u[3:]
            return T, [self.phase(T, u[1], [p - q for p, q in zip(n, nL)]), self.phase(T, u[2], nL)], u[1:3]

        def residual(*u):
            T, ph, V = parts(list(u))
            H, total = mp.fsum(p[2] for p in ph), mp.fsum(V)
            out = [((H - ph[0][0] * total if spec == 'UV' else H) - E) / scale,
                   total / b - 1 if spec == 'UV' else ph[0][0] / a - 1]
            if two:
                out += [ph[1][0] / ph[0][0] - 1] + [p - q for p, q in zip(ph[0][1], ph[1][1])]
            return out
        # Newton with the variables scaled by their start
        s = [abs(v) for v in start]
        z = mp.findroot(lambda *q: residual(*[v * w for v, w in zip(q, s)]), [v / w for v, w in zip(start, s)],
                        tol=mp.mpf(10) ** (-1.5 * mp.mp.dps), maxsteps=40, multidimensional=True)
        u = [v * w for v, w in zip(z, s)]
        T, ph, V = parts(u)
        H, P, total = mp.fsum(p[2] for p in ph), ph[0][0], mp.fsum(V)
        nL = u[3:] if two else None
        amounts = [mp.fsum(n) - mp.fsum(nL), mp.fsum(nL)] if two else [mp.fsum(n)]
        return {'phases': [(v, p[2]) for v, p in zip(V, ph)], 'T': T, 'P': P, 'V': total, 'H': H, 'U': H - P * total, 'amounts': amounts, 'nL': nL}

    def liquid(self, T, P, n):
        """H [J] of the liquid root holding n at (T, P)."""
        T, P, n = mp.mpf(T), mp.mpf(P), [mp.mpf(v) for v in n]
        B = mp.fsum(v * b for v, b in zip(n, self.b))
        V = mp.findroot(lambda q: self.phase(T, q * B, n)[0] / P - 1, (mp.mpf('1.15'), mp.mpf('1.2')), tol=mp.mpf(10) ** -20) * B
        return self.phase(T, V, n)[2]

    def dew(self, V, n, T, liquid_volume, x):
        """The state at which the last trace of liquid leaves a vapour n filling V: {T, P, U}. The arguments after n
        are starts: temperature, molar volume of the liquid and its composition."""
        V, n = mp.mpf(V), [mp.mpf(v) for v in n]
        scale = [mp.mpf(T), mp.mpf(liquid_volume)] + [mp.mpf(1)] * self.nc

        def residual(*q):
            t, v, *w = [a * s for a, s in zip(q, scale)]
            P, lnf, _ = self.phase(t, V, n)
            Pl, lnfl, _ = self.phase(t, v * mp.fsum(w), w)
            return [Pl / P - 1, mp.fsum(w) - 1] + [a - b for a, b in zip(lnf, lnfl)]
        z = mp.findroot(residual, [mp.mpf(1), mp.mpf(1)] + [mp.mpf(v) for v in x], tol=mp.mpf(10) ** -30, maxsteps=40,
                        multidimensional=True)
        t = z[0] * scale[0]
        P, _, H = self.phase(t, V, n)
        return {'T': t, 'P': P, 'U': H - P * V}

    def jacobian(self, spec, a, b, n, state):
        """d(T, P or V, amounts)/d(n, a, b) by central differences of the 40-digit solution."""
        base = [mp.mpf(v) for v in n] + [mp.mpf(a), mp.mpf(b)]
        N = mp.fsum(base[:-2])
        columns = []
        for k in range(len(base)):
            h = mp.mpf(10) ** -12 * (max(abs(base[k]), N) if k < len(n) else abs(base[k]))
            values = []
            for sign in (1, -1):
                w = list(base)
                w[k] += sign * h
                r = self.solve(spec, w[-2], w[-1], w[:-2], state)
                values.append([r['T'], r['P' if spec == 'UV' else 'V'], *r['amounts']])
            columns.append([(p - q) / (2 * h) for p, q in zip(*values)])
        return [[float(c[i]) for c in columns] for i in range(len(columns[0]))]
