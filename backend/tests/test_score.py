"""The final score: 0.7 loudness + 0.3 likeness, as long as the bark sounds enough like a dog."""

import numpy as np
import pytest

import score
import scoring_config as cfg


@pytest.mark.parametrize(
    "likeness, expected",
    [(cfg.LIKENESS_GATE - 0.01, 0.0), (cfg.LIKENESS_GATE, 0.7 * 0.8 + 0.3 * 0.3), (0.95, 0.7 * 0.8 + 0.3 * 0.95)],
)
def test_score_mixes_loudness_and_likeness_once_it_sounds_like_a_dog(monkeypatch, likeness, expected):
    monkeypatch.setattr(score.likeness, "bark_probability", lambda audio, sr: likeness)
    monkeypatch.setattr(score, "loudness_score", lambda lufs, cal: 0.8)
    result = score.score(np.zeros(16000, dtype=np.float32) + 0.1, 16000)
    assert result["score"] == pytest.approx(expected)
    assert result["loudness"] == 0.8 and result["likeness"] == likeness
