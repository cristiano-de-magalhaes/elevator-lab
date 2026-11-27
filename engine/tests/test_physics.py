import pytest

from elevlab.sim import physics


def travel_time(distance_m, vmax, accel, dt):
    pos, speed, t = 0.0, 0.0, 0.0
    peak = 0.0
    while True:
        pos, speed, arrived = physics.step(pos, speed, distance_m, vmax, accel, dt)
        t += dt
        peak = max(peak, speed)
        assert speed <= vmax + 1e-9
        if arrived:
            return t, pos, peak


@pytest.mark.parametrize("dt", [0.1, 0.25, 0.5])
def test_trapezoid_travel_time(dt):
    # 10 floors x 3.5 m, 2.5 m/s, 1 m/s^2: accel 2.5 s + cruise 11.5 s + brake 2.5 s = 16.5 s
    t, pos, peak = travel_time(35.0, 2.5, 1.0, dt)
    assert pos == 35.0
    assert peak == pytest.approx(2.5)
    assert t == pytest.approx(16.5, abs=max(1.0, 2 * dt))


def test_short_hop_never_reaches_top_speed():
    # one floor: triangle profile, t = 2*sqrt(d/a) = 3.74 s
    t, _, peak = travel_time(3.5, 4.0, 1.0, 0.1)
    assert peak < 2.0
    assert t == pytest.approx(3.74, abs=0.5)


def test_stopping_distance():
    assert physics.stopping_distance(2.0, 1.0) == 2.0
