"""Lightweight scipy-only Kennedy & O'Hagan (2001) Bayesian model calibration skeleton."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from pydantic import BaseModel, ConfigDict
from scipy.linalg import LinAlgError, cho_factor, cho_solve
from scipy.optimize import minimize

from vortra_core.exceptions import PhysicsValidationError


class KOHResult(BaseModel):
    """Summary of Kennedy & O'Hagan (P971) L-BFGS-B calibration fit."""

    model_config = ConfigDict(extra="forbid")

    theta_hat: list[float]
    theta_names: list[str]
    rho_scale: float
    sigma_f: float
    lengthscale: float
    sigma_noise: float
    neg_log_marginal_likelihood: float
    rmse_model_only: float
    rmse_calibrated: float
    r2_calibrated: float
    converged: bool
    n_obs: int


@dataclass(slots=True)
class KOHPrediction:
    """Predictive mean, standard deviation, and model/discrepancy decomposition."""

    mean: np.ndarray
    std: np.ndarray
    model_term: np.ndarray
    discrepancy_mean: np.ndarray


def _validate_xy(x: np.ndarray, y: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray | None]:
    x_arr = np.asarray(x, dtype=np.float64)
    if x_arr.ndim == 1:
        x_arr = x_arr[:, None]
    if x_arr.ndim != 2 or x_arr.shape[0] < 2 or x_arr.shape[1] < 1:
        raise PhysicsValidationError(
            f"x must have shape (n >= 2, d >= 1), got {x_arr.shape}"
        )
    if not bool(np.all(np.isfinite(x_arr))):
        raise PhysicsValidationError("x contains NaN or Inf values")

    if y is None:
        return x_arr, None

    y_arr = np.asarray(y, dtype=np.float64).reshape(-1)
    if y_arr.shape[0] != x_arr.shape[0]:
        raise PhysicsValidationError(
            f"Mismatched sample count: x has {x_arr.shape[0]}, y has {y_arr.shape[0]}"
        )
    if not bool(np.all(np.isfinite(y_arr))):
        raise PhysicsValidationError("y contains NaN or Inf values")
    return x_arr, y_arr


def _rbf_kernel(x1: np.ndarray, x2: np.ndarray, sigma_f: float, lengthscale: float) -> np.ndarray:
    diff = x1[:, None, :] - x2[None, :, :]
    sq_dist = np.sum(diff**2, axis=2)
    return (sigma_f**2) * np.exp(-0.5 * sq_dist / (lengthscale**2))


class KOHCalibrator:
    """Scipy-only Kennedy & O'Hagan calibrator: y_exp(x) = rho * eta(x, theta) + delta_gp(x) + eps."""

    def __init__(
        self,
        eta_model: Callable[[np.ndarray, np.ndarray], np.ndarray],
        theta_bounds: list[tuple[float, float]],
        theta_names: list[str] | None = None,
        rho_bounds: tuple[float, float] = (0.5, 2.0),
        fit_rho: bool = True,
    ) -> None:
        if not theta_bounds:
            raise PhysicsValidationError("theta_bounds must contain at least one parameter bound")
        for idx, (lo, hi) in enumerate(theta_bounds):
            if not (math.isfinite(lo) and math.isfinite(hi)) or lo > hi:
                raise PhysicsValidationError(f"Invalid theta_bounds[{idx}]: {(lo, hi)}")
        if not (math.isfinite(rho_bounds[0]) and math.isfinite(rho_bounds[1])) or rho_bounds[0] > rho_bounds[1]:
            raise PhysicsValidationError(f"Invalid rho_bounds: {rho_bounds}")
        if theta_names is not None and len(theta_names) != len(theta_bounds):
            raise PhysicsValidationError("theta_names length must match theta_bounds length")

        self.eta_model = eta_model
        self.theta_bounds = [(float(lo), float(hi)) for lo, hi in theta_bounds]
        self.theta_names = (
            list(theta_names)
            if theta_names is not None
            else [f"theta_{i}" for i in range(len(theta_bounds))]
        )
        self.rho_bounds = (float(rho_bounds[0]), float(rho_bounds[1]))
        self.fit_rho = bool(fit_rho)

        # State populated by fit()
        self._x_train: np.ndarray | None = None
        self._x_mean: np.ndarray | None = None
        self._x_scale: np.ndarray | None = None
        self._x_norm: np.ndarray | None = None
        self._y_train: np.ndarray | None = None
        self._theta_hat: np.ndarray | None = None
        self._rho_hat: float = 1.0
        self._sigma_f: float = 1.0
        self._lengthscale: float = 1.0
        self._sigma_noise: float = 1e-3
        self._cho_l: np.ndarray | None = None
        self._alpha: np.ndarray | None = None

    def fit(
        self,
        x_exp: np.ndarray,
        y_exp: np.ndarray,
        theta_init: np.ndarray | None = None,
    ) -> KOHResult:
        """Fit theta, rho_scale, and GP discrepancy hyperparameters via L-BFGS-B marginal likelihood."""
        x_arr, y_arr = _validate_xy(x_exp, y_exp)
        assert y_arr is not None
        n_obs = x_arr.shape[0]
        n_theta = len(self.theta_bounds)

        x_mean = np.mean(x_arr, axis=0)
        x_std = np.std(x_arr, axis=0)
        x_scale = np.where(x_std > 1e-12, x_std, 1.0)
        x_norm = (x_arr - x_mean) / x_scale

        y_std = float(np.std(y_arr))
        y_scale = max(y_std, float(np.mean(np.abs(y_arr))) * 0.1, 1e-3)

        if theta_init is not None:
            th0 = np.asarray(theta_init, dtype=np.float64).reshape(-1)
            if th0.shape[0] != n_theta or not bool(np.all(np.isfinite(th0))):
                raise PhysicsValidationError("Invalid theta_init shape or non-finite values")
            th0 = np.clip(
                th0,
                [b[0] for b in self.theta_bounds],
                [b[1] for b in self.theta_bounds],
            )
        else:
            th0 = np.array([0.5 * (lo + hi) for lo, hi in self.theta_bounds], dtype=np.float64)

        bounds: list[tuple[float, float]] = list(self.theta_bounds)
        if self.fit_rho:
            bounds.append(self.rho_bounds)
        log_sf_bounds = (math.log(1e-4 * y_scale), math.log(10.0 * y_scale))
        log_ell_bounds = (math.log(0.05), math.log(20.0))
        log_sn_bounds = (math.log(1e-5 * y_scale), math.log(2.0 * y_scale))
        bounds.extend([log_sf_bounds, log_ell_bounds, log_sn_bounds])

        def _unpack(params: np.ndarray) -> tuple[np.ndarray, float, float, float, float]:
            theta = params[:n_theta]
            idx = n_theta
            if self.fit_rho:
                rho = float(params[idx])
                idx += 1
            else:
                rho = 1.0
            sf = math.exp(float(params[idx]))
            ell = math.exp(float(params[idx + 1]))
            sn = math.exp(float(params[idx + 2]))
            return theta, rho, sf, ell, sn

        def _nll(params: np.ndarray) -> float:
            theta, rho, sf, ell, sn = _unpack(params)
            eta = np.asarray(self.eta_model(x_arr, theta), dtype=np.float64).reshape(-1)
            if eta.shape[0] != n_obs or not bool(np.all(np.isfinite(eta))):
                return 1e12
            resid = y_arr - rho * eta
            k_mat = _rbf_kernel(x_norm, x_norm, sf, ell)
            diag_idx = np.diag_indices(n_obs)
            k_mat[diag_idx] += sn**2 + 1e-8 * (y_scale**2)
            try:
                cho_l, lower = cho_factor(k_mat, lower=True, check_finite=False)
                alpha = cho_solve((cho_l, lower), resid, check_finite=False)
            except LinAlgError:
                return 1e12
            log_det = 2.0 * float(np.sum(np.log(np.diag(cho_l))))
            return 0.5 * float(resid @ alpha) + 0.5 * log_det + 0.5 * n_obs * math.log(2.0 * math.pi)

        # Deterministic multi-start L-BFGS-B for robustness against local minima
        starts: list[np.ndarray] = []
        base_gp = [math.log(0.2 * y_scale), math.log(1.0), math.log(0.05 * y_scale)]
        th_lo = np.array([b[0] for b in self.theta_bounds], dtype=np.float64)
        th_hi = np.array([b[1] for b in self.theta_bounds], dtype=np.float64)
        th_starts = [
            th0,
            0.75 * th0 + 0.25 * th_lo,
            0.75 * th0 + 0.25 * th_hi,
        ]
        for th_s in th_starts:
            vec = list(th_s)
            if self.fit_rho:
                vec.append(float(np.clip(1.0, self.rho_bounds[0], self.rho_bounds[1])))
            vec.extend(base_gp)
            starts.append(np.asarray(vec, dtype=np.float64))

        best_res = None
        for p0 in starts:
            res = minimize(_nll, p0, method="L-BFGS-B", bounds=bounds)
            if best_res is None or float(res.fun) < float(best_res.fun):
                best_res = res

        assert best_res is not None
        theta_hat, rho_hat, sf_hat, ell_hat, sn_hat = _unpack(np.asarray(best_res.x, dtype=np.float64))

        eta_hat = np.asarray(self.eta_model(x_arr, theta_hat), dtype=np.float64).reshape(-1)
        resid_hat = y_arr - rho_hat * eta_hat
        k_final = _rbf_kernel(x_norm, x_norm, sf_hat, ell_hat)
        k_final[np.diag_indices(n_obs)] += sn_hat**2 + 1e-8 * (y_scale**2)
        cho_l, _ = cho_factor(k_final, lower=True, check_finite=False)
        alpha = cho_solve((cho_l, True), resid_hat, check_finite=False)

        self._x_train = x_arr
        self._x_mean = x_mean
        self._x_scale = x_scale
        self._x_norm = x_norm
        self._y_train = y_arr
        self._theta_hat = theta_hat
        self._rho_hat = rho_hat
        self._sigma_f = sf_hat
        self._lengthscale = ell_hat
        self._sigma_noise = sn_hat
        self._cho_l = cho_l
        self._alpha = alpha

        pred = self.predict(x_arr)
        rmse_model = float(np.sqrt(np.mean(resid_hat**2)))
        rmse_cal = float(np.sqrt(np.mean((y_arr - pred.mean) ** 2)))
        ss_tot = float(np.sum((y_arr - np.mean(y_arr)) ** 2))
        ss_res = float(np.sum((y_arr - pred.mean) ** 2))
        r2_cal = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-15 else 1.0

        return KOHResult(
            theta_hat=[float(v) for v in theta_hat],
            theta_names=self.theta_names,
            rho_scale=float(rho_hat),
            sigma_f=float(sf_hat),
            lengthscale=float(ell_hat),
            sigma_noise=float(sn_hat),
            neg_log_marginal_likelihood=float(best_res.fun),
            rmse_model_only=rmse_model,
            rmse_calibrated=rmse_cal,
            r2_calibrated=float(r2_cal),
            converged=bool(best_res.success),
            n_obs=n_obs,
        )

    def predict(self, x_new: np.ndarray) -> KOHPrediction:
        """Predict calibrated mean, total predictive std, and GP discrepancy at x_new."""
        if (
            self._x_norm is None
            or self._x_mean is None
            or self._x_scale is None
            or self._theta_hat is None
            or self._cho_l is None
            or self._alpha is None
        ):
            raise PhysicsValidationError("KOHCalibrator.fit() must be called before predict()")

        x_arr = np.asarray(x_new, dtype=np.float64)
        if x_arr.ndim == 1:
            x_arr = x_arr[:, None]
        if x_arr.ndim != 2 or x_arr.shape[1] != self._x_norm.shape[1]:
            raise PhysicsValidationError(
                f"Expected x_new with {self._x_norm.shape[1]} features, got shape {x_arr.shape}"
            )
        if not bool(np.all(np.isfinite(x_arr))):
            raise PhysicsValidationError("x_new contains NaN or Inf values")

        x_n = (x_arr - self._x_mean) / self._x_scale
        k_star = _rbf_kernel(x_n, self._x_norm, self._sigma_f, self._lengthscale)
        disc_mean = k_star @ self._alpha

        model_term = self._rho_hat * np.asarray(
            self.eta_model(x_arr, self._theta_hat), dtype=np.float64
        ).reshape(-1)
        mean = model_term + disc_mean

        v_mat = cho_solve((self._cho_l, True), k_star.T, check_finite=False)
        var_f = np.maximum(0.0, (self._sigma_f**2) - np.sum(k_star.T * v_mat, axis=0))
        std = np.sqrt(var_f + self._sigma_noise**2)

        return KOHPrediction(
            mean=mean,
            std=std,
            model_term=model_term,
            discrepancy_mean=disc_mean,
        )


def fit_koh_calibration(
    eta_model: Callable[[np.ndarray, np.ndarray], np.ndarray],
    x_exp: np.ndarray,
    y_exp: np.ndarray,
    theta_bounds: list[tuple[float, float]],
    *,
    theta_names: list[str] | None = None,
    theta_init: np.ndarray | None = None,
    rho_bounds: tuple[float, float] = (0.5, 2.0),
    fit_rho: bool = True,
) -> tuple[KOHCalibrator, KOHResult]:
    """Convenience function constructing and fitting a KOHCalibrator."""
    cal = KOHCalibrator(
        eta_model=eta_model,
        theta_bounds=theta_bounds,
        theta_names=theta_names,
        rho_bounds=rho_bounds,
        fit_rho=fit_rho,
    )
    res = cal.fit(x_exp, y_exp, theta_init=theta_init)
    return cal, res
