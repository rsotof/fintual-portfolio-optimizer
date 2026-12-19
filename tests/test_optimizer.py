import numpy as np
import pandas as pd
import pytest

from app.optimizer import InfeasibleError, _redistribute, optimize


def make_returns(mu, vol, t=500, seed=0):
    rng = np.random.default_rng(seed)
    data = np.asarray(mu) / 252 + rng.standard_normal((t, len(mu))) * np.asarray(vol) / np.sqrt(252)
    return pd.DataFrame(data, columns=[f"A{i}" for i in range(len(mu))])


def test_weights_respect_cap_and_sum_to_one():
    r = make_returns([0.3, 0.2, 0.1, 0.05, 0.0], [0.3, 0.25, 0.2, 0.15, 0.1])
    res = optimize(r, risk_level=1.0, max_weight=0.3)
    w = np.array(list(res.weights.values()))
    assert w.sum() == pytest.approx(1, abs=1e-9)
    assert (w <= 0.3 + 1e-12).all() and (w >= 0).all()


def test_equal_expected_returns_fall_back_to_min_variance():
    # mismos retornos esperados -> el desempate debe elegir el de menor varianza
    r = make_returns([0.0] * 4, [0.4, 0.3, 0.2, 0.1], seed=1)
    r = r - r.mean()  # medias exactamente iguales
    res = optimize(r, risk_level=1.0, max_weight=1.0)
    assert res.volatility == pytest.approx(res.min_feasible_volatility, rel=1e-3)


def test_infeasible_cap():
    r = make_returns([0.1] * 3, [0.2] * 3)
    with pytest.raises(InfeasibleError):
        optimize(r, risk_level=1.0, max_weight=0.2)


def test_redistribute_never_breaks_cap():
    w = np.array([0.25, 0.25, 0.2, 0.2, 0.0])  # suma 0.9, dos activos ya en el tope
    out = _redistribute(w, 0.25)
    assert out.sum() == pytest.approx(1)
    assert out.max() <= 0.25
