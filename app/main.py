"""API REST del servicio de optimización de portafolios."""

from __future__ import annotations

import logging
import time

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse

from app.data import DataError, load_returns
from app.optimizer import InfeasibleError, optimize

MAX_FILE_BYTES = 20 * 1024 * 1024  # 20 MB
METHOD_DESCRIPTION = "mean-variance: max expected return s.t. annual volatility <= risk_level"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("portfolio-optimizer")

app = FastAPI(
    title="Portfolio Optimizer",
    version="1.0.0",
    description=(
        "Markowitz long-only con covarianza Ledoit-Wolf y retornos esperados con "
        "shrinkage James-Stein. `risk_level` es la volatilidad anualizada máxima "
        "(0.15 = 15% anual) y `max_weight` el peso máximo por activo."
    ),
)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/docs")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/optimize-portfolio")
async def optimize_portfolio(
    file: UploadFile = File(
        ..., description="CSV de retornos diarios: fecha + una columna por ticker"
    ),
    risk_level: float = Form(..., gt=0, description="Volatilidad anualizada máxima, en decimal"),
    max_weight: float = Form(..., gt=0, le=1, description="Peso máximo por activo, entre 0 y 1"),
    details: bool = Query(False, description="Si es true, agrega métricas del portafolio"),
):
    started = time.perf_counter()
    raw = await file.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise HTTPException(413, f"El archivo supera {MAX_FILE_BYTES // (1024 * 1024)} MB.")

    try:
        returns, data_warnings = await run_in_threadpool(load_returns, raw)
        result = await run_in_threadpool(optimize, returns, risk_level, max_weight)
    except (DataError, InfeasibleError) as exc:
        raise HTTPException(422, str(exc)) from exc

    log.info(
        "optimize assets=%d obs=%d risk=%.4f max_w=%.4f vol=%.4f ms=%.0f",
        returns.shape[1],
        returns.shape[0],
        risk_level,
        max_weight,
        result.volatility,
        (time.perf_counter() - started) * 1000,
    )

    body: dict = {"optimal_portfolio": result.weights}
    if details:
        body["details"] = {
            "method": METHOD_DESCRIPTION,
            "expected_annual_return": round(result.expected_return, 6),
            "annual_volatility": round(result.volatility, 6),
            "sharpe_ratio_rf0": round(result.sharpe, 4),
            "min_feasible_volatility": round(result.min_feasible_volatility, 6),
            "risk_constraint_binding": result.risk_constraint_binding,
            "mean_shrinkage_intensity": round(result.shrinkage_mean, 4),
            "covariance_shrinkage_intensity": round(result.shrinkage_cov, 4),
            "n_assets": returns.shape[1],
            "n_observations": result.n_observations,
            "warnings": data_warnings + result.warnings,
        }
    return body
