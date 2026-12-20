"""Путь записанного жеста в долях экрана, без начальной и конечной точек."""
from __future__ import annotations

import math


def validate_path(raw) -> list[list[float]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= 16:
        raise ValueError("Для траектории свайпа нужны от 1 до 16 промежуточных точек.")
    points = []
    for pair in raw:
        if not isinstance(pair, list) or len(pair) != 2 or not all(
                type(v) in (float, int) and 0 <= v <= 1 and math.isfinite(v) for v in pair):
            raise ValueError("Каждая точка свайпа должна содержать две координаты от 0 до 1.")
        points.append([float(pair[0]), float(pair[1])])
    return points


def validate_swipe(x1, y1, x2, y2, duration, path):
    if type(duration) not in (int, float) or not 0 < duration < math.inf:
        raise ValueError("Для длительности свайпа укажите положительное конечное число.")
    start, end = validate_path([[x1, y1], [x2, y2]])
    return [start, *validate_path(path), end]
