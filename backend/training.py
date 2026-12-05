"""Train the likeness model on clips admins labelled on the Review page.

YAMNet itself stays frozen (it's a TFLite file). What gets trained is a small
logistic regression on each clip's pooled YAMNet embedding (likeness.pooled), and
likeness mixes its output in with scoring_config.TRAINED_WEIGHT once an admin
activates it.

Training data:
- Player recordings labelled bark / not_bark. Each one's target is the admin's
  "how dog-like" slider (clips.manual_score) when set, else 1 for bark and 0 for
  not_bark. Unusable clips are left out. They weigh scoring_config.HUMAN_CLIP_WEIGHT
  each, because human barks are what the game scores.
- The benchmark clips (real dog barks and household sounds, benchmark/download.py)
  at weight 1, when they are on disk. They keep the model from forgetting what a
  real dog and a vacuum sound like.

A run holds out 20% of the labelled player clips. It reports how often the
current likeness and the new one agree with the labels on that held-out set
(likeness >= LIKENESS_GATE versus target >= 0.5). It then refits on all the data
and saves the model, inactive. An admin compares the numbers and activates it, or
not. Models live in Postgres (likeness_models) so they survive redeploys; clip
features are cached in clip_features so each clip only goes through YAMNet once.

Routes (admins only):
    GET  /api/admin/training               status, label counts, saved models
    POST /api/admin/training               start a run in the background
    POST /api/admin/training/<id>/activate use a model for scoring
    POST /api/admin/training/off           back to the pretrained likeness only
"""

from __future__ import annotations

import io
import json
import re
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
from scipy.optimize import minimize

import accounts
import likeness
import scoring_config as cfg
from audio_io import load_audio
from storage import get_storage

MIN_PER_CLASS = 5  # labelled player clips needed on each side before training
TEST_FRACTION = 0.2
L2 = 1e-2
SEED = 0
TARGETS = {"bark": 1.0, "not_bark": 0.0}

status: dict = {"running": False, "step": None, "error": None, "finishedAt": None}


def _feature_key() -> str:
    # Raw (b) also depends on how many reference frames are averaged.
    return f"{likeness.settings()}_k{cfg.SIMILARITY_TOP_K}"


# ---------- the model ----------


def fit(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> dict:
    """Weighted logistic regression with soft targets (0..1) and L2, on standardised features."""
    mean = x.mean(axis=0)
    std = np.maximum(x.std(axis=0), 1e-6)
    z = (x - mean) / std
    w = w / w.sum()

    def loss(theta: np.ndarray) -> tuple[float, np.ndarray]:
        coef, b = theta[:-1], theta[-1]
        logits = z @ coef + b
        p = 1 / (1 + np.exp(-logits))
        # log(1 + e^x) computed stably
        nll = np.sum(w * (np.logaddexp(0, logits) - y * logits))
        grad = z.T @ (w * (p - y))
        return nll + L2 / 2 * coef @ coef, np.append(grad + L2 * coef, np.sum(w * (p - y)))

    theta = minimize(loss, np.zeros(z.shape[1] + 1), jac=True, method="L-BFGS-B").x
    return {"mean": mean, "std": std, "w": theta[:-1], "b": float(theta[-1])}


def _pack(head: dict) -> bytes:
    buf = io.BytesIO()
    np.savez(buf, mean=head["mean"], std=head["std"], w=head["w"], b=np.array(head["b"]))
    return buf.getvalue()


def _unpack(data: bytes) -> dict:
    f = np.load(io.BytesIO(data))
    return {"mean": f["mean"], "std": f["std"], "w": f["w"], "b": float(f["b"])}


def _agreement(likeness_values: np.ndarray, targets: np.ndarray) -> float:
    """Share of clips where passing the likeness gate matches the label."""
    return float(np.mean((likeness_values >= cfg.LIKENESS_GATE) == (targets >= 0.5)))


def evaluate(head: dict, x: np.ndarray, y: np.ndarray) -> dict:
    """Current likeness vs. likeness with this model, on held-out clips (features from likeness.clip_features)."""
    base = np.array([likeness.base_likeness(r[-2], r[-1]) for r in x])
    new = np.array([likeness.mix(b, t) for b, t in zip(base, likeness.head_probability(head, x[:, :-2]))])
    return {
        "clips": len(y),
        "currentAgreement": _agreement(base, y),
        "newAgreement": _agreement(new, y),
        "currentError": float(np.mean(np.abs(base - y))),
        "newError": float(np.mean(np.abs(new - y))),
    }


# ---------- data ----------


def _human_rows() -> list[tuple]:
    with accounts.connect() as conn:
        return conn.execute(
            """
            SELECT c.id, c.storage_key, c.label, c.manual_score, f.features
            FROM clips c LEFT JOIN clip_features f ON f.clip_id = c.id AND f.version = %s
            WHERE c.label IN ('bark', 'not_bark')
            ORDER BY c.created_at
            """,
            (_feature_key(),),
        ).fetchall()


def _clip_audio_features(storage_key: str) -> np.ndarray:
    data, _ = get_storage().open(storage_key)
    with tempfile.NamedTemporaryFile(suffix=Path(storage_key).suffix) as f:
        f.write(data)
        f.flush()
        audio, sr = load_audio(f.name)
    return likeness.clip_features(audio, sr)


def human_data() -> tuple[np.ndarray, np.ndarray]:
    """Features and targets for every labelled player clip, computing missing features once."""
    xs, ys = [], []
    rows = _human_rows()
    for i, (clip_id, key, label, manual, cached) in enumerate(rows):
        status["step"] = f"Reading player clips ({i + 1}/{len(rows)})"
        if cached is not None:
            feats = np.frombuffer(cached, dtype="<f4").astype(np.float64)
        else:
            try:
                feats = _clip_audio_features(key)
            except Exception as err:  # a clip whose audio is gone or won't decode is skipped
                print(f"Skipping clip {clip_id}: {err}", file=sys.stderr)
                continue
            with accounts.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO clip_features (clip_id, version, features) VALUES (%s, %s, %s)
                    ON CONFLICT (clip_id) DO UPDATE SET version = EXCLUDED.version, features = EXCLUDED.features
                    """,
                    (clip_id, _feature_key(), feats.astype("<f4").tobytes()),
                )
                conn.commit()
        xs.append(feats)
        ys.append(float(manual) if manual is not None else TARGETS[label])
    return (np.array(xs) if xs else np.zeros((0, 2050))), np.array(ys)


def benchmark_data() -> tuple[np.ndarray, np.ndarray]:
    """Features for the benchmark clips on disk (cached to a file), or empty arrays without them."""
    from benchmark.data import clips

    paths = [(p, 1.0) for p in clips("yes")] + [(p, 0.0) for p in clips("no")]
    if not paths:
        return np.zeros((0, 2050)), np.zeros(0)
    cache = likeness.CACHE_DIR / f"benchmark_features_{_feature_key()}_{len(paths)}.npz"
    if cache.exists():
        f = np.load(cache)
        return f["x"], f["y"]
    xs = []
    for i, (path, _) in enumerate(paths):
        status["step"] = f"Reading benchmark clips ({i + 1}/{len(paths)})"
        xs.append(likeness.clip_features(*load_audio(path)))
    x, y = np.array(xs), np.array([t for _, t in paths])
    np.savez(cache, x=x, y=y)
    return x, y


# ---------- a run ----------


def train() -> int:
    """Fit, evaluate and save a model (inactive). Returns its id."""
    hx, hy = human_data()
    bark, not_bark = int(np.sum(hy >= 0.5)), int(np.sum(hy < 0.5))
    if bark < MIN_PER_CLASS or not_bark < MIN_PER_CLASS:
        raise ValueError(
            f"Label at least {MIN_PER_CLASS} barks and {MIN_PER_CLASS} not-barks first "
            f"(you have {bark} and {not_bark})."
        )
    bx, by = benchmark_data()

    status["step"] = "Training"
    order = np.random.default_rng(SEED).permutation(len(hy))
    n_test = max(2, int(len(hy) * TEST_FRACTION))
    test, train_idx = order[:n_test], order[n_test:]

    def fit_on(idx: np.ndarray) -> dict:
        x = np.vstack([hx[idx][:, :-2], bx[:, :-2]])
        y = np.concatenate([hy[idx], by])
        w = np.concatenate([np.full(len(idx), cfg.HUMAN_CLIP_WEIGHT), np.ones(len(by))])
        return fit(x, y, w)

    held_out = evaluate(fit_on(train_idx), hx[test], hy[test])
    head = fit_on(np.arange(len(hy)))
    metrics = {
        "heldOut": held_out,
        "playerClips": len(hy),
        "playerBarks": bark,
        "benchmarkClips": len(by),
        "humanWeight": cfg.HUMAN_CLIP_WEIGHT,
        "trainedWeight": cfg.TRAINED_WEIGHT,
    }
    with accounts.connect() as conn:
        model_id = conn.execute(
            "INSERT INTO likeness_models (feature_version, weights, metrics) VALUES (%s, %s, %s) RETURNING id",
            (_feature_key(), _pack(head), json.dumps(metrics)),
        ).fetchone()[0]
        conn.commit()
    return model_id


def _run() -> None:
    try:
        train()
        status["error"] = None
    except Exception as err:
        status["error"] = str(err)
    finally:
        status.update(running=False, step=None, finishedAt=time.time())


def start() -> None:
    if status["running"]:
        raise accounts.AccountError(409, "Training is already running.")
    status.update(running=True, step="Starting", error=None)
    threading.Thread(target=_run, daemon=True).start()


# ---------- using a model ----------


def activate(model_id: int | None) -> None:
    """Score with this model (None: pretrained likeness only)."""
    with accounts.connect() as conn:
        row = None
        if model_id is not None:
            row = conn.execute(
                "SELECT weights, feature_version FROM likeness_models WHERE id = %s", (model_id,)
            ).fetchone()
            if row is None:
                raise accounts.AccountError(404, "No such model.")
            if row[1] != _feature_key():
                raise accounts.AccountError(409, "That model was trained with other scoring settings. Train a new one.")
        conn.execute("UPDATE likeness_models SET active = coalesce(id = %s, false)", (model_id,))
        conn.commit()
    likeness.set_head(_unpack(row[0]) if row else None)


def load_active() -> None:
    """At startup: score with the active model, if there is one and it matches the current settings."""
    with accounts.connect() as conn:
        row = conn.execute("SELECT weights, feature_version FROM likeness_models WHERE active ORDER BY id DESC LIMIT 1").fetchone()
    if row and row[1] == _feature_key():
        likeness.set_head(_unpack(row[0]))
        print("Likeness: using the trained model")


def overview() -> dict:
    with accounts.connect() as conn:
        counts = dict(conn.execute("SELECT coalesce(label, 'unlabelled'), count(*) FROM clips GROUP BY 1").fetchall())
        models = conn.execute(
            "SELECT id, created_at, metrics, active, feature_version = %s FROM likeness_models ORDER BY id DESC LIMIT 20",
            (_feature_key(),),
        ).fetchall()
    return {
        "status": status,
        "counts": counts,
        "minPerClass": MIN_PER_CLASS,
        "models": [
            {"id": i, "createdAt": at.isoformat(), "metrics": m, "active": active, "usable": usable}
            for i, at, m, active, usable in models
        ],
    }


def handle(handler: BaseHTTPRequestHandler, method: str) -> None:
    import clips  # the admin check lives with the other admin routes

    path = urlparse(handler.path).path
    try:
        clips._require_admin(handler)
        activate_match = re.fullmatch(r"/api/admin/training/(\d+)/activate", path)
        if method == "GET" and path == "/api/admin/training":
            pass
        elif method == "POST" and path == "/api/admin/training":
            start()
        elif method == "POST" and activate_match:
            activate(int(activate_match.group(1)))
        elif method == "POST" and path == "/api/admin/training/off":
            activate(None)
        else:
            return handler._send_json(404, {"error": "Not found"})
        handler._send_json(200, overview())
    except (clips.ClipError, accounts.AccountError) as err:
        handler._send_json(err.status, {"error": err.message})
    except Exception as err:
        handler._send_json(500, {"error": str(err)})
