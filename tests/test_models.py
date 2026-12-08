"""
核心算法单元测试
"""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from fund_monitor.models import constrained_wls, kalman_filter
from fund_monitor.validation import find_weights_at_date, mae_symmetric, top_k_overlap


class TestConstrainedWLS:
    def test_non_negative(self):
        np.random.seed(42)
        T, n = 60, 5
        X = np.random.randn(T, n) * 0.01
        true_w = np.array([0.3, 0.2, 0.1, 0.0, 0.0])
        y = X @ true_w + np.random.randn(T) * 0.001

        w = constrained_wls(y, X, half_life=30, stock_cap=0.95)
        assert np.all(w >= 0), "Weights must be non-negative"

    def test_sum_cap(self):
        np.random.seed(42)
        T, n = 60, 5
        X = np.random.randn(T, n) * 0.01
        y = X @ np.ones(n) * 0.5 + np.random.randn(T) * 0.001

        w = constrained_wls(y, X, half_life=30, stock_cap=0.9)
        assert w.sum() <= 0.9 + 1e-6, "Weight sum must respect cap"

    def test_recovery(self):
        """测试在噪声较小情况下能否恢复真实权重。"""
        np.random.seed(123)
        T, n = 100, 4
        X = np.random.randn(T, n) * 0.01
        true_w = np.array([0.4, 0.3, 0.2, 0.1])
        y = X @ true_w + np.random.randn(T) * 0.0001

        w = constrained_wls(y, X, half_life=60, stock_cap=0.95, ridge_lambda=1e-6)
        np.testing.assert_allclose(w, true_w, atol=0.05)


class TestKalmanFilter:
    def test_output_shape(self):
        np.random.seed(42)
        T, n = 50, 3
        X = np.random.randn(T, n) * 0.01
        y = X @ np.array([0.5, 0.3, 0.2]) + np.random.randn(T) * 0.001
        dates = [f"2024-01-{i+1:02d}" for i in range(T)]

        history = kalman_filter(y, X, dates)
        assert len(history) == T
        assert history[0]["weights"].shape == (n,)

    def test_constraints(self):
        np.random.seed(42)
        T, n = 50, 3
        X = np.random.randn(T, n) * 0.01
        y = np.random.randn(T) * 0.01
        dates = [f"2024-01-{i+1:02d}" for i in range(T)]

        history = kalman_filter(y, X, dates, stock_cap=0.9)
        for h in history:
            w = h["weights"]
            assert np.all(w >= 0)
            assert w.sum() <= 0.9 + 1e-6


class TestValidation:
    def test_find_weights_no_lookahead(self):
        history = [
            {"date": "2024-01-01", "weights": np.array([1.0])},
            {"date": "2024-01-02", "weights": np.array([2.0])},
            {"date": "2024-01-03", "weights": np.array([3.0])},
        ]
        w = find_weights_at_date(history, "2024-01-02")
        np.testing.assert_array_equal(w, np.array([2.0]))

        w = find_weights_at_date(history, "2023-12-31")
        assert w is None

    def test_mae_symmetric(self):
        true = {"电子": 10.0, "医药": 5.0}
        est = {"电子": 8.0, "医药": 7.0, "银行": 2.0}
        mae = mae_symmetric(true, est, ["电子", "医药", "银行"])
        expected = (2.0 + 2.0 + 2.0) / 3
        assert abs(mae - expected) < 1e-6

    def test_top_k_overlap(self):
        true = {"电子": 10.0, "医药": 8.0, "银行": 6.0}
        est = {"电子": 9.0, "医药": 7.0, "食品": 5.0}
        overlap, inds = top_k_overlap(true, est, k=2)
        assert overlap == 2
        assert set(inds) == {"电子", "医药"}


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
