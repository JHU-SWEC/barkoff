"""The final score: loudness, as long as the bark sounds enough like a dog."""

import numpy as np
import pytest

import score
import scoring_config as cfg


@pytest.mark.parametrize(
    "likeness, expected",
    [(cfg.LIKENESS_GATE - 0.01, 0.0), (cfg.LIKENESS_GATE, 0.8), (0.95, 0.8)],
)
def test_score_is_loudness_once_it_sounds_like_a_dog(monkeypatch, likeness, expected):
    monkeypatch.setattr(score.likeness, "bark_probability", lambda audio, sr: likeness)
    monkeypatch.setattr(score, "loudness_score", lambda lufs, cal: 0.8)
    result = score.score(np.zeros(16000, dtype=np.float32) + 0.1, 16000)
    assert result["score"] == expected
    assert result["loudness"] == 0.8 and result["likeness"] == likeness
