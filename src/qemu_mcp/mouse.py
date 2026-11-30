"""Absolute QEMU pointer events, coordinate conversion, and click paths."""
from __future__ import annotations

import math
import random
from collections.abc import Iterator
from typing import Any

from .control import bounded_number

_BUTTONS = {'left', 'right', 'middle'}
_POINTER_UPDATE_HZ = 60
_CLICK_MOVE_MIN_S = 0.10
_CLICK_MOVE_PEAK_PIXELS_PER_S = 1800
_OVERSHOOT_THRESHOLD_PIXELS = 500
_OVERSHOOT_RADIUS_PIXELS = 120
_CORRECTION_SPREAD_PIXELS = 10


def validate_button(button: str) -> None:
    if button not in _BUTTONS:
        raise ValueError('button must be left, right or middle')


def coordinates(x: float, y: float, width: int, height: int, mode: str) -> tuple[float, float]:
    if mode not in ('pixels', 'normalized'):
        raise ValueError('coordinate_mode must be pixels or normalized')
    if mode == 'normalized':
        bounded_number(x, 'x', 0, 1)
        bounded_number(y, 'y', 0, 1)
        return x, y
    bounded_number(x, 'x', 0, width - 1)
    bounded_number(y, 'y', 0, height - 1)
    return x / max(width - 1, 1), y / max(height - 1, 1)


def move_events(x: float, y: float) -> list[dict[str, Any]]:
    bounded_number(x, 'x', 0, 1)
    bounded_number(y, 'y', 0, 1)
    return [{'type': 'abs', 'data': {'axis': axis, 'value': round(value * 32767)}} for axis, value in [('x', x), ('y', y)]]


def interpolate(start: tuple[float, float], end: tuple[float, float], progress: float) -> tuple[float, float]:
    if progress == 1:
        return end
    return start[0] + (end[0] - start[0]) * progress, start[1] + (end[1] - start[1]) * progress


def _offset_control(point: tuple[float, float], normal: tuple[float, float], distance: float) -> tuple[float, float]:
    return (
        min(1.0, max(0.0, point[0] + normal[0] * distance)),
        min(1.0, max(0.0, point[1] + normal[1] * distance)),
    )


def click_path(start: tuple[float, float], end: tuple[float, float], display_size: tuple[int, int]) -> Iterator[tuple[float, tuple[float, float]]]:
    """Yield paced cursor steps, with an optional correction on long moves."""
    width, height = display_size
    spans = max(width - 1, 1), max(height - 1, 1)
    span_x, span_y = spans
    distance = math.hypot((end[0] - start[0]) * span_x, (end[1] - start[1]) * span_y)
    if distance > _OVERSHOOT_THRESHOLD_PIXELS:
        # Ghost Cursor samples uniformly in a disk around the destination.
        angle = math.tau * random.random()
        radius = _OVERSHOOT_RADIUS_PIXELS * math.sqrt(random.random())
        waypoint = (end[0] + radius * math.cos(angle) / span_x, end[1] + radius * math.sin(angle) / span_y)
        if waypoint != end and all(0 <= axis <= 1 for axis in waypoint):
            yield from _curve_steps(start, waypoint, spans)
            yield from _curve_steps(waypoint, end, spans, max_spread=_CORRECTION_SPREAD_PIXELS)
            return
    yield from _curve_steps(start, end, spans)


def _curve_steps(
    start: tuple[float, float], end: tuple[float, float], spans: tuple[int, int], *, max_spread: float = 120,
) -> Iterator[tuple[float, tuple[float, float]]]:
    if start == end:
        return
    span_x, span_y = spans
    dx = (end[0] - start[0]) * span_x
    dy = (end[1] - start[1]) * span_y
    distance = math.hypot(dx, dy)
    normal = (-dy / distance / span_x, dx / distance / span_y)
    spread = min(0.12 * distance, max_spread)
    first_offset = random.uniform(0.55, 1.0) * spread
    second_offset = random.uniform(0.55, 1.0) * spread
    first_anchor = interpolate(start, end, 1 / 3)
    second_anchor = interpolate(start, end, 2 / 3)

    # Like Ghost Cursor, offset both controls to the same side. Keeping the
    # controls on-screen keeps the entire curve on-screen, including at edges.
    side = random.choice((-1, 1))
    for direction in (side, -side):
        first_control = _offset_control(first_anchor, normal, direction * first_offset)
        second_control = _offset_control(second_anchor, normal, direction * second_offset)
        if first_control != first_anchor or second_control != second_anchor:
            break

    points = (start, first_control, second_control, end)
    longest_segment = max(
        math.hypot((b[0] - a[0]) * span_x, (b[1] - a[1]) * span_y)
        for a, b in zip(points, points[1:])
    )
    # The Bézier derivative is bounded by three times the longest control
    # segment, and smoothstep adds a factor of at most 1.5 to the speed.
    duration = max(_CLICK_MOVE_MIN_S, 4.5 * longest_segment / _CLICK_MOVE_PEAK_PIXELS_PER_S)
    steps = math.ceil(duration * _POINTER_UPDATE_HZ)
    interval = duration / steps
    for step in range(1, steps):
        fraction = step / steps
        progress = fraction * fraction * (3 - 2 * fraction)
        first = interpolate(start, first_control, progress)
        middle = interpolate(first_control, second_control, progress)
        last = interpolate(second_control, end, progress)
        yield interval, interpolate(
            interpolate(first, middle, progress),
            interpolate(middle, last, progress),
            progress,
        )
    yield interval, end
