"""
核心算法模块
- 约束 WLS：使用 scipy.optimize.minimize 实现非负+仓位上限约束
- 卡尔曼滤波：参考渤海证券研报，带投影约束
"""
import logging
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import minimize

logger = logging.getLogger(__name__)


def constrained_wls(y: np.ndarray, X: np.ndarray,
                    half_life: float = 30.0,
                    stock_cap: float = 0.95,
                    ridge_lambda: float = 1e-4,
                    prior: Optional[np.ndarray] = None) -> np.ndarray:
    """
    带约束的加权最小二乘回归。

    min_w  sum_t weight_t * (y_t - X_t @ w)^2 + ridge_lambda * ||w - prior||^2
    s.t.   w >= 0
           sum(w) <= stock_cap

    参数：
        y: (T,) 基金收益率
        X: (T, n) 行业指数收益率
        half_life: 时间衰减半衰期（交易日）
        stock_cap: 股票仓位上限
        ridge_lambda: 岭正则化系数（相对先验）
        prior: 先验权重，若为 None 则使用等权
    """
    T, n = X.shape
    if T == 0:
        return np.zeros(n)

    if prior is None:
        prior = np.ones(n) / n * stock_cap * 0.8

    # 时间衰减权重
    lambda_decay = np.log(2) / half_life
    weights = np.exp(-lambda_decay * (T - 1 - np.arange(T)))

    def objective(w):
        residual = y - X @ w
        fit = np.sum(weights * residual ** 2)
        reg = ridge_lambda * np.sum((w - prior) ** 2)
        return fit + reg

    def gradient(w):
        residual = y - X @ w
        grad_fit = -2 * X.T @ (weights * residual)
        grad_reg = 2 * ridge_lambda * (w - prior)
        return grad_fit + grad_reg

    # 初始值：先验或等权
    w0 = prior.copy()
    w0 = np.clip(w0, 0, stock_cap)
    if w0.sum() > stock_cap:
        w0 = w0 / w0.sum() * stock_cap

    bounds = [(0.0, stock_cap) for _ in range(n)]
    constraints = [{"type": "ineq", "fun": lambda w: stock_cap - np.sum(w)}]

    result = minimize(
        objective, w0, jac=gradient, bounds=bounds,
        constraints=constraints, method="SLSQP",
        options={"maxiter": 500, "ftol": 1e-10}
    )

    if not result.success:
        logger.warning(f"WLS optimization failed: {result.message}, using unconstrained fallback")
        # 回退：无约束解 + 投影
        W = np.diag(weights)
        XtWX = X.T @ W @ X + ridge_lambda * np.eye(n)
        XtWy = X.T @ W @ y + ridge_lambda * prior
        try:
            w = np.linalg.solve(XtWX, XtWy)
        except np.linalg.LinAlgError:
            w = np.linalg.lstsq(XtWX, XtWy, rcond=None)[0]
        w = np.clip(w, 0, stock_cap)
        if w.sum() > stock_cap:
            w = w / w.sum() * stock_cap
        return w

    w = np.clip(result.x, 0, stock_cap)
    if w.sum() > stock_cap:
        w = w / w.sum() * stock_cap
    return w


def rolling_constrained_wls(fund_returns: np.ndarray,
                            index_returns: np.ndarray,
                            dates: List[str],
                            window: int = 60,
                            half_life: float = 30.0,
                            stock_cap: float = 0.95,
                            ridge_lambda: float = 1e-4) -> List[Dict]:
    """滚动约束 WLS 估计。"""
    T = len(fund_returns)
    n = index_returns.shape[1]
    history = []
    prior = None

    for t in range(window, T):
        y = fund_returns[t - window:t]
        X = index_returns[t - window:t]
        w = constrained_wls(y, X, half_life=half_life,
                            stock_cap=stock_cap, ridge_lambda=ridge_lambda,
                            prior=prior)
        history.append({
            "date": dates[t],
            "weights": w.copy(),
        })
        # 使用上期结果作为先验，增强时序稳定性
        prior = w

    return history


def kalman_filter(fund_returns: np.ndarray,
                  index_returns: np.ndarray,
                  dates: List[str],
                  Q_diag: float = 1e-4,
                  R_val: float = 1e-4,
                  stock_cap: float = 0.95,
                  init_weights: Optional[np.ndarray] = None) -> List[Dict]:
    """
    卡尔曼滤波估计行业仓位。

    状态方程：w_t = w_{t-1} + eta_t,  eta_t ~ N(0, Q)
    观测方程：r_t = H_t @ w_t + eps_t, eps_t ~ N(0, R)

    参考渤海证券研报设置：
    - 状态噪音 Q 较小，反映大规模基金调仓缓慢
    - 观测噪音 R 反映净值估算误差
    - 每步更新后投影到可行域（非负 + 总仓位上限）
    """
    T, n = index_returns.shape

    if init_weights is None:
        x = np.ones(n) / n * stock_cap * 0.8
    else:
        x = init_weights.copy()

    P = np.eye(n) * 0.01
    Q = np.eye(n) * Q_diag
    R = R_val

    history = []

    for t in range(T):
        # 预测
        x_pred = x.copy()
        P_pred = P + Q

        H = index_returns[t]
        PHt = P_pred @ H
        S = H @ PHt + R

        if abs(S) < 1e-12:
            history.append({"date": dates[t], "weights": x.copy()})
            continue

        K = PHt / S
        z = fund_returns[t] - H @ x_pred
        x = x_pred + K * z

        # Joseph 形式更新协方差，保持正定性
        I_KH = np.eye(n) - np.outer(K, H)
        P = I_KH @ P_pred @ I_KH.T + np.outer(K, K) * R

        # 投影约束：非负 + 总仓位上限
        x_proj = np.maximum(x, 0.0)
        total = x_proj.sum()
        if total > stock_cap:
            x_proj = x_proj / total * stock_cap
        elif total < 1e-8:
            x_proj = np.ones(n) / n * stock_cap * 0.8

        history.append({"date": dates[t], "weights": x_proj.copy()})

    return history


def lasso_wls(fund_returns: np.ndarray,
              index_returns: np.ndarray,
              dates: List[str],
              window: int = 60,
              half_life: float = 30.0,
              alpha: float = 0.001,
              stock_cap: float = 0.95) -> List[Dict]:
    """
    Lasso + 时间衰减加权（参考方正金工）。
    使用 sklearn Lasso，然后投影到可行域。
    """
    try:
        from sklearn.linear_model import Lasso
    except ImportError:
        logger.warning("sklearn not available, skipping Lasso")
        return []

    T = len(fund_returns)
    history = []

    for t in range(window, T):
        y = fund_returns[t - window:t]
        X = index_returns[t - window:t]

        lambda_decay = np.log(2) / half_life
        weights = np.exp(-lambda_decay * (window - 1 - np.arange(window)))
        sqrt_w = np.sqrt(weights)

        Xw = X * sqrt_w[:, None]
        yw = y * sqrt_w

        model = Lasso(alpha=alpha, fit_intercept=False, max_iter=2000)
        model.fit(Xw, yw)
        w = model.coef_

        # 投影到可行域
        w = np.maximum(w, 0.0)
        total = w.sum()
        if total > stock_cap:
            w = w / total * stock_cap
        elif total < 1e-8:
            w = np.ones(X.shape[1]) / X.shape[1] * stock_cap * 0.8

        history.append({"date": dates[t], "weights": w.copy()})

    return history
