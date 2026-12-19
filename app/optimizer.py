"""Optimización media-varianza (Markowitz) con estimadores robustos.

Problema que se resuelve:

    max_w   mu' w
    s.a.    sqrt(w' Σ w) <= risk_level       (volatilidad anualizada)
            sum(w) = 1
            0 <= w_i <= max_weight           (long-only, tope por activo)

donde
    Σ  = covarianza Ledoit-Wolf de los retornos diarios, anualizada (x252)
    mu = media muestral con shrinkage James-Stein (Jorion, 1986), anualizada (x252)
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cvxpy as cp
import numpy as np
import pandas as pd
from sklearn.covariance import LedoitWolf

TRADING_DAYS = 252
WEIGHT_TOL = 1e-4  # pesos menores a 0.01% se consideran polvo y se eliminan


class InfeasibleError(ValueError):
    """Los parámetros no admiten un portafolio factible (HTTP 422)."""


@dataclass
class OptimizationResult:
    weights: dict[str, float]
    expected_return: float
    volatility: float
    sharpe: float
    min_feasible_volatility: float
    risk_constraint_binding: bool
    shrinkage_mean: float
    shrinkage_cov: float
    n_observations: int
    warnings: list[str] = field(default_factory=list)


def estimate_covariance(returns: pd.DataFrame) -> tuple[np.ndarray, float]:
    lw = LedoitWolf().fit(returns.values)
    cov = lw.covariance_ * TRADING_DAYS
    cov = (cov + cov.T) / 2  # simetría numérica
    return cov, float(lw.shrinkage_)


def estimate_mean(returns: pd.DataFrame, daily_cov: np.ndarray) -> tuple[np.ndarray, float]:
    """Media con shrinkage James-Stein hacia la media de corte transversal."""
    t, n = returns.shape
    mu = returns.mean().to_numpy(dtype=float)
    if n < 3:
        return mu * TRADING_DAYS, 0.0
    target = np.full(n, mu.mean())
    diff = mu - target
    try:
        quad = float(diff @ np.linalg.solve(daily_cov, diff))
    except np.linalg.LinAlgError:
        quad = float(diff @ np.linalg.pinv(daily_cov) @ diff)
    delta = 1.0 if quad <= 0 else min(1.0, (n - 2) / (t * quad))
    mu_js = (1 - delta) * mu + delta * target
    return mu_js * TRADING_DAYS, float(delta)


def _solve(problem: cp.Problem) -> None:
    for solver in ("CLARABEL", "SCS"):
        try:
            problem.solve(solver=solver)
        except cp.error.SolverError:
            continue
        if problem.status in (cp.OPTIMAL, cp.OPTIMAL_INACCURATE):
            return
    raise InfeasibleError(f"El optimizador no encontró solución (estado: {problem.status}).")


def _redistribute(weights: np.ndarray, max_weight: float) -> np.ndarray:
    """Reparte el residuo (1 - suma) entre activos con holgura bajo el tope, sin violarlo."""
    w = weights.copy()
    residual = 1.0 - w.sum()
    if abs(residual) < 1e-12:
        return w
    if residual > 0:
        room = np.where(w > 0, max_weight - w, 0.0)
        if room.sum() <= 0:
            room = max_weight - w
    else:
        room = w.copy()
    room = np.clip(room, 0, None)
    w += residual * room / room.sum()
    return np.clip(w, 0, max_weight)


def optimize(returns: pd.DataFrame, risk_level: float, max_weight: float) -> OptimizationResult:
    tickers = list(returns.columns)
    n = len(tickers)
    warnings: list[str] = []

    if max_weight * n < 1 - 1e-9:
        raise InfeasibleError(
            f"Con {n} activos y max_weight={max_weight} no es posible invertir el 100%: "
            f"max_weight debe ser al menos {1 / n:.4f}."
        )

    cov, shrink_cov = estimate_covariance(returns)
    mu, shrink_mu = estimate_mean(returns, cov / TRADING_DAYS)

    w = cp.Variable(n)
    sigma = cp.psd_wrap(cov)
    base = [cp.sum(w) == 1, w >= 0, w <= max_weight]

    # 1) Mínima varianza factible: dice si el risk_level pedido es alcanzable.
    min_var = cp.Problem(cp.Minimize(cp.quad_form(w, sigma)), base)
    _solve(min_var)
    min_vol = float(np.sqrt(max(min_var.value, 0.0)))

    if risk_level < min_vol - 1e-6:
        raise InfeasibleError(
            f"risk_level={risk_level} es menor que la volatilidad anual mínima alcanzable "
            f"con estos activos y max_weight ({min_vol:.4f})."
        )

    # 2) Máximo retorno esperado sujeto al presupuesto de riesgo.
    max_ret = cp.Problem(
        cp.Maximize(mu @ w),
        [*base, cp.quad_form(w, sigma) <= risk_level**2],
    )
    _solve(max_ret)
    best_return = float(max_ret.value)

    # 3) Desempate lexicográfico: entre todos los portafolios que logran (casi) ese
    #    retorno, el de menor varianza. Importa cuando el shrinkage deja retornos
    #    esperados parecidos o iguales (ej. shrinkage = 1 -> mínima varianza).
    tol = 1e-6 * max(1.0, abs(best_return))
    tie_break = cp.Problem(
        cp.Minimize(cp.quad_form(w, sigma)),
        [*base, mu @ w >= best_return - tol, cp.quad_form(w, sigma) <= risk_level**2],
    )
    try:
        _solve(tie_break)
    except InfeasibleError:
        _solve(max_ret)  # numéricamente raro; nos quedamos con la solución de la etapa 2

    weights = np.clip(np.asarray(w.value).ravel(), 0, None)
    weights[weights < WEIGHT_TOL] = 0.0
    weights = _redistribute(weights, max_weight)
    weights = np.round(weights, 6)
    weights = _redistribute(weights, max_weight)  # corrige el residuo del redondeo

    exp_ret = float(mu @ weights)
    vol = float(np.sqrt(weights @ cov @ weights))
    binding = vol >= risk_level * 0.999

    return OptimizationResult(
        weights={t: round(float(x), 6) for t, x in zip(tickers, weights, strict=True)},
        expected_return=exp_ret,
        volatility=vol,
        sharpe=exp_ret / vol if vol > 0 else 0.0,
        min_feasible_volatility=min_vol,
        risk_constraint_binding=bool(binding),
        shrinkage_mean=shrink_mu,
        shrinkage_cov=shrink_cov,
        n_observations=int(returns.shape[0]),
        warnings=warnings,
    )
