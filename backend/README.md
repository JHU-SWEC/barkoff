# Backend: scoring, benchmark and tests

| File | What it does |
| --- | --- |
| `score.py` | Scores a clip: loudness, likeness and the combined score |
| `loudness.py` | Short-term loudness (BS.1770, 400 ms) scored against the player's calibration |
| `likeness.py` | YAMNet dog-likeness (see [README_likeness.md](README_likeness.md)) |
| `audio_io.py` | `load_audio(path)`: WAV directly, anything else through FFmpeg |
| `server.py` | Local HTTP server: scores a take, signs players in, uploads/replays clips |
| `accounts.py` | Email accounts and session cookies. Needs `DATABASE_URL` and Postgres (`docker compose up -d` from the repo root) |
| `clips.py` | Upload/list/replay bark recordings (signed in). Metadata in Postgres; bytes via `storage.py` |
| `leaderboard.py` | `leaderboard` table + `GET /api/leaderboard` (public). Synced from users / solo bests |
| `storage.py` | Clip storage. Default `CLIP_STORAGE=local` → `backend/data/clips/`; `CLIP_STORAGE=supabase` → a private Supabase Storage bucket |
| `db/schema.sql` | Users, sessions, clips, leaderboard, and the tables duels will fill in |
| `db/002_clips.sql` | Migration if the DB was created before the clips table |
| `db/003_leaderboard.sql` | Migration if the DB was created before the leaderboard table |
| `db/004_rounds.sql` | Migration if the DB was created before duels were saved (rounds go up to 5) |
| `db/005_rls.sql` | Migration: row level security on every table, so Supabase's public Data API can't read them |
| `db/006_oauth.sql` | Migration: `users.supabase_user_id` for Google/Apple sign-in |
| `db/007_friends.sql` | Migration: unique `users.username` (backfilled) and the `friendships` table |
| `db/008_clip_reviews.sql` | Migration: `clips.manual_score` and `reviewed_at` for the admin Review page |
| `db/009_clip_labels.sql` | Migration: `clips.label` (bark, not_bark, unusable) for the admin Review page |
| `db/010_training.sql` | Migration: `clip_features` and `likeness_models` for likeness training |
| `training.py` | Trains the likeness model on the Review page's labels (admins), with player recordings weighted up |
| `export_clips.py` | Downloads the labelled clips and a `labels.csv` as a training set |
| `duels.py` | Ranked duels: players, best-of-three rounds on the server clock, Elo at the end |
| `friends.py` | Friend requests by username or email, accept, remove, and quick-add suggestions ranked by mutual friends (`/api/friends`) |
| `matches.py` | Saves a finished ranked duel (match, rounds, both players' Elo and record) and serves `GET /api/matches` |
| `matchmaking.py` | The ranked queue: pairs players by Elo, widening the range the longer they wait |
| `profanity.py` | Blocks slurs and obscene words in display names, guest names and new emails (see its docstring for how it avoids blocking names like Cassandra) |
| `elo.py` | Elo expectation and update (K = 32, start 1200) |
| `benchmark/` | Labelled clips and the likeness report |
| `tests/` | pytest suite |

## Setup

Python 3.10 to 3.14, and FFmpeg for `.webm`/`.m4a` files (Mac: `brew install ffmpeg`).

```bash
cd backend
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Running on Supabase

Local Postgres (`docker compose up -d`) and local clip files are the default.
To use Supabase for the database and clip storage instead:

1. Create a Supabase project. In its SQL editor, run `db/schema.sql`. On a
   database made from an older schema, run the missing `db/00*.sql`
   migrations instead, including `005_rls.sql`.
2. In Storage, create a **private** bucket named `clips`.
3. Before `python server.py`, set:

   ```bash
   export DATABASE_URL='postgresql://postgres.<ref>:<db password>@<region>.pooler.supabase.com:5432/postgres'
   export CLIP_STORAGE=supabase
   export SUPABASE_URL='https://<ref>.supabase.co'
   export SUPABASE_SERVICE_ROLE_KEY='<service_role key>'
   ```

   Use the **session** pooler (port 5432) or the direct connection, not the
   transaction pooler on 6543. The service role key bypasses all access rules:
   keep it on the server and out of git (`.env` is ignored).

The server keeps a small connection pool and caches duel session checks for
30 s, so a remote database doesn't slow down duel polling. Supabase only holds
data: `server.py` (scoring and duels) still runs on its own host. Free projects
pause after a week without activity.

## Google and Apple sign-in

Supabase Auth handles the Google and Apple sign-in itself. The login page sends you
to `<SUPABASE_URL>/auth/v1/authorize?provider=google|apple`, and Supabase returns
you to `/login` with an access token in the URL fragment. The page posts that
token to `POST /api/login/oauth`. The server asks Supabase who the token belongs
to (`/auth/v1/user`) and then issues its usual session cookie, so Elo, duels and
clips work the same as for an email account.

- **New player:** a `users` row with the name from Google or Apple and no usable password.
- **Email already registered with a password:** the Google or Apple sign-in links
  to that account (the email must be verified), so one player keeps one rating.
- Only identities that come from Google or Apple are accepted, and only with a verified email.

Setup, in the Supabase dashboard:

1. **Authentication → URL Configuration:** set **Site URL** to the Vercel URL. Add
   `https://<your-app>.vercel.app/login` and `http://localhost:5173/login` to
   **Redirect URLs**.
2. **Authentication → Sign In / Providers → Google:** enable it and paste a client ID and secret.
   To get them, create an OAuth client in Google Cloud Console (APIs & Services →
   Credentials, type "Web application"). Use
   `https://<ref>.supabase.co/auth/v1/callback` as its authorized redirect URI.
3. **Apple:** this needs a paid Apple Developer account ($99/year). Create a
   Services ID and a Sign in with Apple key, then follow the steps on the
   Supabase Apple provider page. Until Apple is enabled, its button returns an error message.

The frontend reads `VITE_SUPABASE_URL` from `frontend/.env`. That file is committed
because the value is public. The server uses its existing `SUPABASE_URL` and
`SUPABASE_SERVICE_ROLE_KEY`.

## Reviewing clips (admins)

Accounts whose email is in `ADMIN_EMAILS` (comma separated, set on the server)
get a **Review** link in the nav. It steps through every player's stored clips,
solo and duel, newest first, and plays each one. Label it **Bark**, **Not a bark**
(a human sound that isn't a bark) or **Unusable** (silence, noise, broken),
with keys 1 to 3 to go fast. Optionally set the score it should have got
(`clips.label`, `clips.manual_score`). Every admin route (`/api/admin/clips`)
checks the email on the server, so the link being hidden is not the only guard.

Sign-up doesn't verify emails, so only list an address whose account already
exists (or that signs in with Google).

### Training the likeness model

The **Likeness model** card under the reviewer trains on your labels
(`training.py`). YAMNet stays frozen. A small logistic regression learns from
each clip's pooled YAMNet embedding, and once switched on, likeness becomes
`(1 - TRAINED_WEIGHT) × the pretrained mix + TRAINED_WEIGHT × the model`
(`scoring_config.py`, 0.5).

- **Data:** player clips labelled Bark (target 1) or Not a bark (target 0), or
  the "how dog-like" slider value when you set one. Unusable clips are left out.
  The benchmark's real dogs and household sounds are added so the model keeps
  knowing those.
- **Weighting:** each player recording counts `HUMAN_CLIP_WEIGHT` (5) times as
  much as a benchmark clip.
- **Check before use:** each run holds out 20% of the player clips and shows how
  often the current likeness and the new one pass the gate exactly when your
  label says bark. A new model starts off; press **Use** on one that does
  better, or **Switch off** to go back.
- Needs at least 5 labelled barks and 5 not-barks. Each clip goes through YAMNet
  once (cached in `clip_features`), so later runs take seconds. Models are kept in
  `likeness_models`, so the active one survives redeploys. Changing the framing
  or reference settings marks old models Outdated.

To use the labels elsewhere, export them with the same environment as the server:

```bash
python export_clips.py out/          # labelled clips: out/<label>/<id>.<ext> and out/labels.csv
python export_clips.py out/ --all    # every clip, unlabelled ones in out/unlabelled/
```

## Score a take

```bash
python score.py bark.webm
python score.py bark.webm --calibration calibration.json   # from the recorder page's Calibration panel
python score.py bark.webm --json
```

```
Decoded 5.00 s at 48000 Hz
Loudness   -25.0 LUFS, +2.5 LU over your speaking voice  ->  0.50
Likeness  0.61  (YAMNet bark probability)
Score     0.53  (0.7 x loudness + 0.3 x likeness; likeness must reach 0.3)
```

Loudness is the loudest 400 ms window, so a click or mic bump can't count.
It scores 0 at 10 LU under your speaking voice and 1 at 18 LU over it, and
0 if the take barely clears the room noise. Without a calibration file it
assumes a typical speaking voice (-30 LUFS). These constants are at the top
of `loudness.py`.

The score is `0.7 x loudness + 0.3 x likeness`, but only when likeness reaches
`LIKENESS_GATE` (0.3); below that the take scores 0. The weights and gate are in
`scoring_config.py`; `frontend/src/score.ts` repeats them for its explanations.

## Benchmark likeness

```bash
python -m benchmark.download                # once: 280 labelled clips into ~/.cache/barkoff
python -m benchmark.likeness_report         # the current scorer
python -m benchmark.likeness_report --scorer my_module:my_function   # a candidate
```

The clips are 1 s WAVs from
[rmarcosg/bark-detection](https://huggingface.co/datasets/rmarcosg/bark-detection)
(Apache 2.0): 82 barks and 198 other household sounds. The report covers
separation (AUC, false alarms), the spread of real-bark scores, and how the
score holds up when the same bark moves within a 5 s take, gets quieter, or
gets noisier. Paste it into your PR.

Baseline, `likeness.bark_probability` on 2026-11-03:

| Measure | Result |
| --- | --- |
| AUC, barks vs non-barks | 0.943 |
| False alarms at 0.5 | 0.5% |
| Real barks scoring under 0.2 | 38% (median 0.36) |
| Strong bark at 0 s / 2 s / 4 s of a take | 0.67 / 0.77 / 0.71 (alone: 0.84) |
| Same bark at x1 / x0.1 / x0.02 volume | 0.84 / 0.70 / 0.35 |
| Same bark at 20 / 10 dB signal-to-noise | 0.60 / 0.28 |

## Duels

`python server.py` also runs ranked duels for the Duel page. Endpoints are
listed at the top of `server.py`; the rules live in `duels.py`:

- **Queue.** Each player's Elo window starts at ±50 and widens 10 per second
  waited, up to ±400. Two players are paired when their gap fits inside both
  windows, longest-waiting first, closest rating wins.
- **Stage.** Picked when the duel is made (`STAGES`), so both screens' roulettes land on the same map.
- **Rounds.** The server sets each round's countdown start and a random BARK!
  cue 0.5 to 2 s after it. Both pages record the 5 s window and upload it; the
  server scores both with `score.py`. A camera foul or a take that never
  arrives scores 0. First to two round wins; a tie is replayed, five rounds
  at most.
- **Elo** updates once, when the duel ends.

- **Practice vs bot** (`POST /api/duels/bot`, easy, normal or hard): the same
  rounds against a bot that barks a score around its level. Unranked: no Elo,
  no record, and bots stay off the leaderboard.

- **Accounts.** Signed in, you duel as your account: `/api/players` loads your
  Elo and record from Postgres, and every duel call checks that the session
  cookie matches the player id. When a ranked duel ends, `matches.py` writes the
  match, its rounds and both players' new Elo, wins and losses (users and
  leaderboard). With `DATABASE_URL` set, the ranked queue is accounts only;
  guests can still practice against bots. Without it, guests play ranked in
  memory as before (a restart resets them).
- **Friend challenges.** Friends (see `friends.py`) can challenge each other,
  rated or unrated. A challenge stays open 60 s; accepting starts the duel for
  both. Unrated duels change no Elo or record and aren't saved.
- **Face cam.** Off at the start of every duel; either player can flip it any
  round. Faces show only while both have it on. Only the face crop is sent, as
  WebRTC video directly between the browsers (`frontend/src/useFaceLink.ts`).
  The server just passes the offer, answer and ICE messages
  (`/api/duels/<id>/signal`). STUN only, no TURN relay, so on some strict
  networks the faces can't connect and the dogs show instead.
- **Duel clips.** Signed in, each round's take you send is also saved to your
  account as a `duel` clip (16-bit WAV, kept 30 days like solo clips), with the
  round score (0 after a camera foul). Only your own take goes on your account.
  The upload runs in a background thread so the duel doesn't wait on it.
- **Testing two players locally** needs two sessions: sign in to two accounts,
  one in a normal window and one in a private window.

## Tests

```bash
python -m pytest
```

- `test_loudness.py`: known BS.1770 levels, the 400 ms window, the calibration mapping.
- `test_loudness_parity.py`: runs the recorder page's `loudness.ts` in Node
  (22.6+) on the same audio and checks both sides agree within 0.1 LU.
- `test_matchmaking.py`, `test_duels.py`: Elo, the queue, and duel rounds on a fake clock.
- `test_likeness.py`: behaviour on real barks (needs the benchmark clips).
  Targets the current scorer misses are `xfail(strict=True)`: when a change
  fixes one, pytest fails it on purpose so the marker gets removed and the fix
  stays covered.
