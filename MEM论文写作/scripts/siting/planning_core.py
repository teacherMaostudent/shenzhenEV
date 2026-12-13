"""Reconstructed numerical planning core; this is NOT the original experiment code.

Energy inputs to allocate are for the same planning horizon (normally one week).
Distances are physical km, never penalties. Selected zero-demand sites receive
min_piles; a max_piles cap can leave demand unmet and is not a feasibility claim.
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import coo_matrix, csr_matrix


def _array(value, name, ndim=None):
    try:
        raw = np.asarray(value)
        if np.iscomplexobj(raw):
            raise ValueError(f"{name} must be real")
        result = np.asarray(value, dtype=float)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must contain real numbers") from exc
    if ndim is not None and result.ndim != ndim:
        raise ValueError(f"{name} must have {ndim} dimensions")
    if not np.all(np.isfinite(result)):
        raise ValueError(f"{name} must be finite")
    return result


def _nonnegative(value, name, ndim=None):
    result = _array(value, name, ndim)
    if np.any(result < 0):
        raise ValueError(f"{name} must be nonnegative")
    return result


def _scalar(value, name, positive=False):
    result = _nonnegative(value, name, 0)
    if positive and result <= 0:
        raise ValueError(f"{name} must be positive")
    return float(result)


def _flags(value, length, name):
    result = np.asarray(value)
    if result.shape != (length,) or result.dtype.kind != 'b':
        raise ValueError(f"{name} must be a boolean vector of length {length}")
    return result


def normalize_weights(weights):
    """Return finite nonnegative float weights summing to one."""
    weights = _nonnegative(weights, 'weights', 1)
    if weights.size == 0 or not np.any(weights > 0):
        raise ValueError('weights must have a positive sum')
    # Scaling first also handles finite weights whose raw sum overflows.
    scaled = weights / weights.max()
    return scaled / scaled.sum()


# 权重及指标方向由调用方配置传入；调整偏好请改实验配置，而不改公共排名算法。
def topsis(matrix, weights, benefit_flags):
    """Range-normalized weighted TOPSIS, with neutral 0.5 for all ties."""
    matrix = _array(matrix, 'matrix', 2)
    if 0 in matrix.shape:
        raise ValueError('matrix must be nonempty')
    w = normalize_weights(weights)
    if len(w) != matrix.shape[1]:
        raise ValueError('weights length must equal matrix column count')
    flags = _flags(benefit_flags, matrix.shape[1], 'benefit_flags')
    low, high = matrix.min(axis=0), matrix.max(axis=0)
    constant = low == high
    # Divide by column magnitude before subtraction to avoid range overflow.
    magnitude = np.maximum(np.abs(low), np.abs(high))
    magnitude[constant] = 1.0
    scaled = matrix / magnitude
    span = scaled.max(axis=0) - scaled.min(axis=0)
    normalized = np.zeros_like(matrix, dtype=float)
    active = ~constant
    normalized[:, active] = ((scaled[:, active] - scaled[:, active].min(axis=0))
                             / span[active])
    normalized[:, active & ~flags] = 1 - normalized[:, active & ~flags]
    weighted = normalized * w
    # A common weight rescaling leaves the ratio unchanged and avoids underflow.
    peak = weighted.max()
    if peak > 0:
        weighted /= peak
    best, worst = weighted.max(axis=0), weighted.min(axis=0)
    d_best = np.linalg.norm(weighted - best, axis=1)
    d_worst = np.linalg.norm(weighted - worst, axis=1)
    denominator = d_best + d_worst
    scores = np.full(matrix.shape[0], 0.5)
    np.divide(d_worst, denominator, out=scores, where=denominator > 0)
    return {'scores': scores, 'normalized_weights': w,
            'constant_columns': np.flatnonzero(constant).tolist()}


# 输入容量与需求均用预测期 kWh，半径用 km。调用方调整服务半径，不在求解器内部写固定值。
def allocate(demand_kwh, distances_km, capacity_kwh, radius_km):
    """Lexicographic sparse LP: maximize service, then minimize energy * km.

    The second stage fixes the first-stage optimum by equality, enforced within
    HiGHS numerical feasibility tolerance (1e-9 in scaled energy units).
    Returned violations are measured from the actual flows, in original kWh.
    Empty demand/site vectors are allowed when the distance shape agrees.
    """
    demand = _nonnegative(demand_kwh, 'demand_kwh', 1)
    capacity = _nonnegative(capacity_kwh, 'capacity_kwh', 1)
    distances = _nonnegative(distances_km, 'distances_km', 2)
    radius = _scalar(radius_km, 'radius_km')
    n, k = len(demand), len(capacity)
    if distances.shape != (n, k):
        raise ValueError('distances_km shape must be (demand count, site count)')
    total = float(demand.sum())
    if not np.isfinite(total):
        raise ValueError('total demand must be finite')
    flows = np.zeros((n, k), dtype=float)
    row, col = np.nonzero((distances <= radius) & (demand[:, None] > 0)
                          & (capacity[None, :] > 0))
    if total > 0 and len(row):
        scale = float(demand.max())
        edges = np.arange(len(row))
        constraints = coo_matrix((np.ones(2 * len(row)),
                                  (np.concatenate((row, n + col)),
                                   np.concatenate((edges, edges)))),
                                 shape=(n + k, len(row))).tocsr()
        bounds = np.concatenate((demand / scale, np.minimum(capacity, total) / scale))
        options = {'primal_feasibility_tolerance': 1e-9,
                   'dual_feasibility_tolerance': 1e-9}
        first = linprog(-np.ones(len(row)), A_ub=constraints, b_ub=bounds,
                        bounds=(0, None), method='highs', options=options)
        if not first.success:
            raise RuntimeError(f'service LP failed: {first.message}')
        optimum = float(first.x.sum())
        cost = distances[row, col].copy()
        if cost.max() > 0:
            cost /= cost.max()
        second = linprog(cost, A_ub=constraints, b_ub=bounds,
                         A_eq=csr_matrix(np.ones((1, len(row)))), b_eq=[optimum],
                         bounds=(0, None), method='highs', options=options)
        if not second.success:
            raise RuntimeError(f'distance LP failed: {second.message}')
        flows[row, col] = second.x * scale
    served_by_row = flows.sum(axis=1)
    served = float(served_by_row.sum())
    mean_distance = (float(np.sum((flows / served) * distances)) if served > 0 else None)
    return {'flows_kwh': flows,
            'unserved_kwh': np.maximum(demand - served_by_row, 0),
            'served_kwh': served,
            'served_fraction': served / total if total > 0 else 0.0,
            'served_mean_distance_km': mean_distance,
            'capacity_violation_kwh': float(np.maximum(flows.sum(axis=0) - capacity, 0).max(initial=0)),
            'demand_violation_kwh': float(np.maximum(served_by_row - demand, 0).max(initial=0))}


# 容量定额按每日单桩 kWh、时间尺度和上下限换算；这些口径由上层实验传入。
def size_piles(demand_by_site_kwh, selected, horizon_hours, daily_capacity_kwh,
               min_piles, max_piles):
    """Ceil demand / ((hours / 24) * daily capacity), then apply pile limits.

    Selected sites with zero demand still receive min_piles. Unselected sites
    always receive zero. Capping the result does NOT imply all demand is served.
    """
    demand = _nonnegative(demand_by_site_kwh, 'demand_by_site_kwh', 1)
    selected = _flags(selected, len(demand), 'selected')
    hours = _scalar(horizon_hours, 'horizon_hours', positive=True)
    daily = _scalar(daily_capacity_kwh, 'daily_capacity_kwh', positive=True)
    minimum = _scalar(min_piles, 'min_piles')
    maximum = _nonnegative(max_piles, 'max_piles')
    if maximum.ndim > 1 or (maximum.ndim == 1 and maximum.shape != demand.shape):
        raise ValueError('max_piles must be scalar or match demand shape')
    integer_limit = np.iinfo(np.int64).max
    if (minimum != np.floor(minimum) or minimum >= integer_limit
            or np.any(maximum != np.floor(maximum)) or np.any(maximum >= integer_limit)
            or np.any(maximum < minimum)):
        raise ValueError('pile limits must be ordered nonnegative representable integers')
    per_pile = (hours / 24.0) * daily
    if not np.isfinite(per_pile) or per_pile <= 0:
        raise ValueError('horizon capacity must be positive and finite')
    with np.errstate(over='ignore'):
        needed = np.ceil(demand / per_pile)
    capped = np.minimum(np.maximum(needed, minimum), maximum)
    return np.where(selected, capped, 0).astype(np.int64)
