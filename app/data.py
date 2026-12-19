"""Lectura y limpieza del CSV de retornos diarios.

Formato principal (ancho): primera columna = fecha, resto de columnas = tickers.

    date,AAPL,MSFT,GOOG
    2024-01-02,0.0012,-0.0031,0.0005
    ...

También se acepta formato largo (date, ticker, return), que se pivotea a ancho.
"""

from __future__ import annotations

import io

import numpy as np
import pandas as pd

DATE_NAMES = {"date", "fecha", "dates", "day", "dia", "día", "timestamp", "datetime"}
TICKER_NAMES = {"ticker", "symbol", "asset", "activo"}
RETURN_NAMES = {"return", "returns", "retorno", "ret", "value", "valor"}

MIN_OBSERVATIONS = 30  # mínimo de días para estimar covarianza con algo de sentido
MAX_MISSING_FRACTION = 0.20  # activos con más de 20% de datos faltantes se descartan
PERCENT_THRESHOLD = 0.05  # si la mediana |r| diaria supera 5%, asumimos que vienen en %


class DataError(ValueError):
    """Error de validación del archivo de entrada (se traduce a HTTP 422)."""


def _to_wide(df: pd.DataFrame) -> pd.DataFrame:
    cols = {c.lower().strip(): c for c in df.columns}

    # Formato largo: date / ticker / return
    date_col = next((cols[c] for c in cols if c in DATE_NAMES), None)
    ticker_col = next((cols[c] for c in cols if c in TICKER_NAMES), None)
    ret_col = next((cols[c] for c in cols if c in RETURN_NAMES), None)
    if date_col and ticker_col and ret_col and df.shape[1] == 3:
        return df.pivot_table(index=date_col, columns=ticker_col, values=ret_col, aggfunc="last")

    # Formato ancho: la columna de fecha es la nombrada como tal o, si no, la primera
    # columna cuando no es numérica.
    if date_col is None:
        first = df.columns[0]
        if not pd.api.types.is_numeric_dtype(df[first]) or str(first).lower().startswith("unnamed"):
            date_col = first
    if date_col is not None:
        df = df.set_index(date_col)
    return df


def load_returns(raw: bytes) -> tuple[pd.DataFrame, list[str]]:
    """Devuelve (retornos limpios en decimal, advertencias)."""
    if not raw or not raw.strip():
        raise DataError("El archivo está vacío.")

    try:
        df = pd.read_csv(io.BytesIO(raw), sep=None, engine="python")
    except Exception as exc:  # pragma: no cover - mensajes de pandas varían
        raise DataError(f"No se pudo leer el CSV: {exc}") from exc

    if df.shape[1] < 2:
        raise DataError("El CSV debe tener una columna de fecha y al menos un ticker.")

    df = _to_wide(df)
    df.columns = [str(c).strip() for c in df.columns]
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df.replace([np.inf, -np.inf], np.nan)

    # Ordena por fecha cuando el índice es parseable; si no, conserva el orden del archivo
    idx = pd.to_datetime(df.index, errors="coerce")
    if idx.notna().all():
        df.index = idx
        df = df.sort_index()

    warnings: list[str] = []

    df = df.dropna(axis=1, how="all").dropna(axis=0, how="all")
    missing = df.isna().mean()
    dropped = missing[missing > MAX_MISSING_FRACTION].index.tolist()
    if dropped:
        warnings.append(
            f"Se descartaron {len(dropped)} activo(s) con más de "
            f"{int(MAX_MISSING_FRACTION * 100)}% de datos faltantes: {', '.join(dropped)}"
        )
        df = df.drop(columns=dropped)

    df = df.dropna(axis=0, how="any")

    # Activos sin variación no aportan información de riesgo/retorno
    constant = df.columns[df.std(ddof=0) == 0].tolist()
    if constant:
        warnings.append(f"Se descartaron activos con retorno constante: {', '.join(constant)}")
        df = df.drop(columns=constant)

    if df.shape[1] == 0:
        raise DataError("No quedan activos válidos después de limpiar los datos.")
    if df.shape[0] < MIN_OBSERVATIONS:
        raise DataError(
            f"Se necesitan al menos {MIN_OBSERVATIONS} días con datos completos; hay {df.shape[0]}."
        )

    if float(np.nanmedian(np.abs(df.values))) > PERCENT_THRESHOLD:
        df = df / 100.0
        warnings.append("Los retornos parecían venir en porcentaje; se dividieron por 100.")

    return df, warnings
