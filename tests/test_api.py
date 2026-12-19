from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
SAMPLE = Path(__file__).resolve().parents[1] / "sample_data" / "returns.csv"


def post(content: bytes, risk_level, max_weight, details=False):
    url = "/optimize-portfolio" + ("?details=true" if details else "")
    return client.post(
        url,
        files={"file": ("returns.csv", content, "text/csv")},
        data={"risk_level": str(risk_level), "max_weight": str(max_weight)},
    )


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_example_from_statement():
    r = post(SAMPLE.read_bytes(), 1.0, 0.15)
    assert r.status_code == 200
    w = r.json()["optimal_portfolio"]
    assert set(w) == set(pd.read_csv(SAMPLE, index_col=0).columns)
    assert sum(w.values()) == pytest.approx(1, abs=1e-4)
    assert max(w.values()) <= 0.15 + 1e-6
    assert min(w.values()) >= 0


@pytest.mark.parametrize("risk_level", [0.10, 0.12, 0.15, 0.20])
def test_risk_constraint_respected(risk_level):
    r = post(SAMPLE.read_bytes(), risk_level, 0.25, details=True)
    assert r.status_code == 200
    d = r.json()["details"]
    assert d["annual_volatility"] <= risk_level + 1e-4


def test_more_risk_never_lowers_expected_return():
    rets = [
        post(SAMPLE.read_bytes(), rl, 0.3, details=True).json()["details"]["expected_annual_return"]
        for rl in (0.10, 0.14, 0.20)
    ]
    assert rets == sorted(rets)


def test_risk_level_below_minimum_is_422():
    r = post(SAMPLE.read_bytes(), 0.001, 0.15)
    assert r.status_code == 422
    assert "mínima" in r.json()["detail"]


def test_max_weight_too_small_is_422():
    r = post(SAMPLE.read_bytes(), 1.0, 0.01)  # 12 activos * 0.01 < 1
    assert r.status_code == 422


def test_invalid_params_are_422():
    assert post(SAMPLE.read_bytes(), -1, 0.15).status_code == 422
    assert post(SAMPLE.read_bytes(), 0.2, 1.5).status_code == 422


def test_bad_file_is_422():
    assert post(b"", 0.2, 0.2).status_code == 422
    assert post(b"date,A\n2024-01-01,0.01\n", 0.2, 1).status_code == 422


def test_percent_input_and_long_format():
    df = pd.read_csv(SAMPLE, index_col=0)
    pct = (df * 100).to_csv().encode()
    r1 = post(SAMPLE.read_bytes(), 0.15, 0.2).json()["optimal_portfolio"]
    r2 = post(pct, 0.15, 0.2).json()["optimal_portfolio"]
    assert all(abs(r1[k] - r2[k]) < 1e-3 for k in r1)

    long = (
        df.rename_axis("date")
        .reset_index()
        .melt(id_vars="date", var_name="ticker", value_name="return")
    )
    r3 = post(long.to_csv(index=False).encode(), 0.15, 0.2).json()["optimal_portfolio"]
    assert all(abs(r1[k] - r3[k]) < 1e-3 for k in r1)


def test_missing_data_handled():
    df = pd.read_csv(SAMPLE, index_col=0)
    df.iloc[:400, 0] = np.nan  # >20% faltante -> se descarta
    df.iloc[5, 1] = np.nan  # fila suelta -> se elimina
    r = post(df.to_csv().encode(), 0.2, 0.2, details=True)
    assert r.status_code == 200
    assert df.columns[0] not in r.json()["optimal_portfolio"]
    assert r.json()["details"]["warnings"]
