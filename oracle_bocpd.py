"""Lightweight Bayesian online changepoint detection for Oracle research.

Adams & MacKay (2007) with a Normal-Inverse-Gamma observation model, log-space
updates, and a truncated run-length posterior. No live probability is changed.
"""

from math import exp, isfinite, lgamma, log, pi

VERSION = "oracle-bocpd-v1"
DEFAULT_HAZARD = 1. / 60.
DEFAULT_MAX_RUN = 120


def _logsumexp(values):
    peak = max(values)
    if peak == float("-inf"):
        return float("-inf")
    return peak + log(sum(exp(value - peak) for value in values))


def _student_logpdf(x, mu, kappa, alpha, beta):
    """Predictive Student-t density for a Normal-Inverse-Gamma posterior."""
    df = 2. * alpha
    scale2 = beta * (kappa + 1.) / (alpha * kappa)
    if scale2 <= 0 or df <= 0:
        return float("-inf")
    z = (x - mu) ** 2 / scale2
    return (lgamma((df + 1.) / 2.) - lgamma(df / 2.)
            - .5 * log(df * pi * scale2) - ((df + 1.) / 2.) * log(1. + z / df))


class BOCPD:
    """Online detector over a scalar series such as tick returns or signed flow."""

    def __init__(self, hazard=DEFAULT_HAZARD, max_run=DEFAULT_MAX_RUN,
                 mu0=0., kappa0=1., alpha0=1., beta0=1e-4):
        if not 0 < hazard < 1 or max_run < 2:
            raise ValueError("Invalid BOCPD settings")
        self.hazard = float(hazard)
        self.max_run = int(max_run)
        self.prior = (float(mu0), float(kappa0), float(alpha0), float(beta0))
        self.reset()

    def reset(self):
        self.log_run = [0.]
        self.stats = [self.prior]
        self.last = None
        self.n = 0
        self.map_run = 0
        self.previous_map = 0

    def update(self, value):
        if value is None or not isfinite(value):
            return self.snapshot()
        x = float(value)
        log_h = log(self.hazard)
        log_1mh = log(1. - self.hazard)
        predictive = [_student_logpdf(x, *params) for params in self.stats]
        growth = [lp + pred + log_1mh for lp, pred in zip(self.log_run, predictive)]
        changepoint = _logsumexp([lp + pred + log_h for lp, pred in zip(self.log_run, predictive)])
        log_joint = [changepoint, *growth]
        norm = _logsumexp(log_joint)
        self.log_run = [value - norm for value in log_joint]
        updated = [self.prior]
        for mu, kappa, alpha, beta in self.stats:
            kappa_n = kappa + 1.
            mu_n = (kappa * mu + x) / kappa_n
            alpha_n = alpha + .5
            beta_n = beta + .5 * kappa * (x - mu) ** 2 / kappa_n
            updated.append((mu_n, kappa_n, alpha_n, max(beta_n, 1e-12)))
        self.stats = updated
        if len(self.log_run) > self.max_run:
            tail = _logsumexp(self.log_run[self.max_run - 1:])
            self.log_run = [*self.log_run[:self.max_run - 1], tail]
            self.stats = self.stats[:self.max_run]
        self.previous_map = self.map_run
        self.map_run = max(range(len(self.log_run)), key=self.log_run.__getitem__)
        self.last = x
        self.n += 1
        return self.snapshot()

    def snapshot(self):
        if not self.n:
            return {"version": VERSION, "n": 0, "changepoint_probability": None,
                    "expected_run_length": None, "map_run_length": None,
                    "run_length_collapse": None}
        probabilities = [exp(value) for value in self.log_run]
        total = sum(probabilities) or 1.
        probabilities = [value / total for value in probabilities]
        expected = sum(run * mass for run, mass in enumerate(probabilities))
        collapse = max(0., float(self.previous_map - self.map_run))
        scale = max(1., float(self.previous_map))
        return {"version": VERSION, "n": self.n,
                "changepoint_probability": float(probabilities[0]),
                "expected_run_length": float(expected),
                "map_run_length": int(self.map_run),
                "run_length_collapse": float(min(1., collapse / scale))}


def combine(*snapshots):
    """Max-pool fresh detector snapshots into one bounded regime-shift score."""
    usable = [row for row in snapshots if row and row.get("changepoint_probability") is not None]
    if not usable:
        return {"version": VERSION, "changepoint_probability": None,
                "run_length_collapse": None, "score": 0.}
    probability = max(row["changepoint_probability"] for row in usable)
    collapse = max((row.get("run_length_collapse") or 0.) for row in usable)
    score = max(0., min(1., .7 * probability + .3 * collapse))
    return {"version": VERSION, "changepoint_probability": float(probability),
            "run_length_collapse": float(collapse), "score": float(score),
            "detectors": len(usable)}
