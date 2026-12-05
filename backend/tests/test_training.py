import numpy as np

import likeness
import training


def _data(n=200, seed=0):
    rng = np.random.default_rng(seed)
    y = (rng.random(n) > 0.5).astype(float)
    x = rng.normal(0, 1, (n, 6))
    x[:, 0] += 3 * (y - 0.5)  # one informative column
    return x, y


def test_fit_learns_a_separable_signal():
    x, y = _data()
    head = training.fit(x, y, np.ones(len(y)))
    p = likeness.head_probability(head, x)
    assert np.mean((p >= 0.5) == (y >= 0.5)) > 0.9


def test_weights_favour_the_heavier_clips():
    # Same features, opposite labels: the heavier group decides the prediction.
    x = np.vstack([np.ones((10, 3)), np.ones((10, 3))]) + np.random.default_rng(1).normal(0, 0.01, (20, 3))
    y = np.array([1.0] * 10 + [0.0] * 10)
    heavy_bark = training.fit(x, y, np.array([5.0] * 10 + [1.0] * 10))
    assert likeness.head_probability(heavy_bark, x).mean() > 0.7


def test_pack_round_trip():
    x, y = _data(50)
    head = training.fit(x, y, np.ones(len(y)))
    back = training._unpack(training._pack(head))
    assert np.allclose(likeness.head_probability(head, x), likeness.head_probability(back, x))


def test_mix_blends_only_with_a_model(monkeypatch):
    monkeypatch.setattr(likeness.cfg, "TRAINED_WEIGHT", 0.5)
    assert likeness.mix(0.2, None) == 0.2
    assert likeness.mix(0.2, 0.8) == 0.5
