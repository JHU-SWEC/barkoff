# Pages and user flow

The plan for the frontend's pages: where players go, what works today, and what each page is waiting on. The game itself is described in the root README.

## User flow

```mermaid
flowchart TD
  Open([Open site]) --> Login
  Login -->|Sign in or guest| Home
  Home --> Solo[Single player]
  Home --> Duel
  Home --> Leaderboard
  Home --> Profile
  Solo -->|Bark scored| Results
  Duel -->|Match over| Results
  Results -->|Play again| Solo
  Results -->|Rematch| Duel
  Results --> Leaderboard
  Profile -->|Recalibrate| Solo
```

The site opens on Home. Sign in lives in the top bar and on Profile. A scored Solo take links to `/results?mode=solo`.

## Pages

| Route | Page | Status | What's real today | What it's waiting on |
| --- | --- | --- | --- | --- |
| `/login` | Login | **Real** | Email and password, Google and Apple (through Supabase Auth, once the providers are enabled), or continue as guest | — |
| `/` | Home | Partly real | Mode cards, dog picker (8 dogs, saved in this browser), Mic check, Elo/record when signed in, Top dogs from `/api/leaderboard` | Saving the dog pick to the account |
| `/solo` | Single player | **Real** | The whole recorder: record, countdown, calibration, camera check; each take is scored as soon as it's recorded; saves scores in this browser; when signed in, every take's audio is uploaded (takes that fail the camera check too, but they don't count toward bests) | Calibration synced to the account |
| `/duel` | Duel | **Real** | Full-screen fighting game. Camera gate (fit the outline to continue), Elo queue with a walking search screen or practice vs a bot (easy, normal, hard), stage roulette, best of three with a 5 s bark window on the server's clock, your face on your dog, both barks scored by the server, Elo update. Signed in, ranked results are saved to your account; guests can practice (and play ranked only when the server runs without Postgres). To duel yourself, sign in to two accounts in a normal and a private window Friends can challenge each other (rated or unrated) from the menu. Face cam: when both players switch it on, each sees the other's face on their dog (live, browser to browser). | A socket instead of polling; a TURN relay for strict networks |
| `/results` | Results | Partly real | `?mode=solo`: the latest scored take, its breakdown, personal best, and replay when the clip was uploaded. From a finished duel: its real rounds. Otherwise: sample duel | Loading a past duel by id |
| `/profile` | Profile | Partly real | Mic check, display name, @username, your dog, Elo and record, friends (quick add from up to 10 suggested players ranked by mutual friends, add by @username or email, accept, remove), recent ranked duels, saved bark replays when signed in | Opening a past duel's rounds |
| `/leaderboard` | Leaderboard | **Real** | Live rankings from the `leaderboard` table | Elo changes from ranked duels |
| `/review` | Review | **Real** | Admins only (server `ADMIN_EMAILS`): step through every player's stored clips (solo and duel), listen, label each as bark, not a bark or unusable (keys 1 to 3), optionally with how dog-like it sounds; the Likeness model card trains a model on the labels (player clips weighted 5×), shows held-out results, and switches it on or off; `backend/export_clips.py` downloads the labelled set | Retraining automatically as labels come in |

Anything else redirects to Home. Sample content lives in `src/sampleData.ts`, and every stub says so on the page. As a real API lands, delete its export and the compiler will point at each place to replace.

## Suggested build order

1. ~~**Solo to Results.**~~ Done: scored takes are saved in `src/soloResults.ts` (localStorage) and shown on Results. Takes' audio still doesn't survive navigation.
2. **Mic check gate.** Send first-time players to calibration before their first bark.
3. ~~**Accounts.**~~ Email, password, display name, and solo clip uploads are in Postgres (+ local object storage).
4. ~~**Duel.**~~ Done: `backend/duels.py`, `matchmaking.py` and `matches.py`, `src/useDuel.ts`. Ranked results save to accounts.
5. ~~**Leaderboard.**~~ Reads the `leaderboard` table, which ranked duels update.

## Decisions needed

- **Solo rules.** The README says one bark per run, 15 seconds. The page still has the recorder's 3 to 15 second lengths and unlimited retakes. Which do we ship?
- **Mic check placement.** The README puts it before sign-in. It could also be a step inside Single player, which is where it lives now. A dedicated page would be an eighth route.
- **Score scale.** The API returns 0 to 1, so a great bark reads `0.83`. Would `83` feel more like a game? It's a display-only change, but it should be consistent across every page.
- **Guest play.** Decided for now: with Postgres running, ranked duels need an account; guests practice against bots. Revisit if guests should get a separate ranked pool.
- **Stack.** The README lists Next.js and Tailwind, but the frontend is Vite, React Router and plain CSS. Either update the README or plan the move before more pages are built.

## Working on a page

Each page is one `.tsx` and one `.css` file in `src/pages/`, so two people on different pages shouldn't touch the same files. To add a page, create those two files and add one line to the route table in `src/App.tsx`. Shared styles live in `src/index.css`; change them with care, because every page uses them.
