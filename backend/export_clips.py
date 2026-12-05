"""Download the labelled clips from the Review page as a training set.

    python export_clips.py out/            labelled clips only
    python export_clips.py out/ --all      every clip, labelled or not

Writes out/<label>/<clip id>.<ext> (unlabelled ones go in out/unlabelled/) and
out/labels.csv with the label, manual score, the automatic scores and where the
clip came from. Uses the same DATABASE_URL and CLIP_STORAGE settings as server.py.
Files already in out/ are skipped, so running it again only fetches new clips.
Train from labels.csv: a clip relabelled since an earlier export leaves its old
copy behind in the old label's folder.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import accounts
from storage import get_storage

COLUMNS = ["file", "label", "manual_score", "kind", "score", "loudness", "likeness",
           "loudness_lufs", "calibrated", "duration_s", "clip_id", "user_id", "created_at"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--all", action="store_true", help="include clips nobody has labelled yet")
    args = parser.parse_args()

    with accounts.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT storage_key, label, manual_score, kind, score, loudness, likeness,
                   loudness_lufs, calibrated, duration_s, id, user_id, created_at
            FROM clips {"" if args.all else "WHERE label IS NOT NULL"}
            ORDER BY created_at
            """
        ).fetchall()

    storage = get_storage()
    args.out.mkdir(parents=True, exist_ok=True)
    fetched = missing = 0
    with open(args.out / "labels.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(COLUMNS)
        for key, label, *rest in rows:
            clip_id = rest[-3]
            file = Path(label or "unlabelled") / f"{clip_id}{Path(key).suffix}"
            path = args.out / file
            if not path.exists():
                try:
                    data, _ = storage.open(key)
                except FileNotFoundError:
                    missing += 1
                    continue
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data)
                fetched += 1
            writer.writerow([file.as_posix(), label or "", *rest])
    print(f"{len(rows) - missing} clips in {args.out} ({fetched} downloaded, {missing} missing from storage)")


if __name__ == "__main__":
    main()
