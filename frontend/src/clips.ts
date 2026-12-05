import type { ScoreResult } from './score'

// Signed-in bark clips. Bytes live in object storage on the server; this module
// only talks to /api/clips. Guests skip upload and keep scores in localStorage.

export interface Clip {
  id: string
  userId: string
  kind: 'solo' | 'duel'
  contentType: string
  byteSize: number
  durationS: number | null
  score: number
  loudness: number
  likeness: number
  loudnessLufs: number | null
  overSpeechLu: number | null
  calibrated: boolean
  clientTakeId: number | null
  createdAt: string
  expiresAt: string
  audioUrl: string
}

const UNREACHABLE = 'The server isn’t reachable. Start it with python backend/server.py.'

/** foul: the camera check's reason when it failed; the clip is kept but doesn't count toward bests. */
export async function uploadClip(blob: Blob, result: ScoreResult, clientTakeId: number, foul?: string): Promise<Clip> {
  const contentType = blob.type || 'audio/webm'
  const meta = {
    kind: 'solo',
    contentType,
    clientTakeId,
    score: result.score,
    loudness: result.loudness,
    likeness: result.likeness,
    loudnessLufs: result.loudness_lufs,
    overSpeechLu: result.over_speech_lu,
    durationS: result.duration_s,
    calibrated: result.calibrated,
    foul,
  }

  let res: Response
  try {
    res = await fetch('/api/clips', {
      method: 'POST',
      headers: {
        'Content-Type': contentType,
        'X-Barkoff-Meta': JSON.stringify(meta),
      },
      body: blob,
    })
  } catch {
    throw new Error(UNREACHABLE)
  }
  const payload = await res.json().catch(() => null)
  if (!res.ok || !payload?.clip) throw new Error(payload?.error ?? UNREACHABLE)
  return payload.clip as Clip
}

export async function listClips(kind: 'solo' | 'duel' = 'solo', limit = 10): Promise<Clip[]> {
  let res: Response
  try {
    res = await fetch(`/api/clips?kind=${kind}&limit=${limit}`)
  } catch {
    throw new Error(UNREACHABLE)
  }
  const payload = await res.json().catch(() => null)
  if (!res.ok) throw new Error(payload?.error ?? UNREACHABLE)
  return (payload?.clips as Clip[] | undefined) ?? []
}

// Admin review (accounts in the server's ADMIN_EMAILS): every player's clips, labelled by hand.

export const LABELS = [
  { value: 'bark', name: 'Bark', hint: 'sounds like a dog barking' },
  { value: 'not_bark', name: 'Not a bark', hint: 'a human sound that isn’t a bark: talking, shouting, howling' },
  { value: 'unusable', name: 'Unusable', hint: 'silence, noise, a broken recording' },
] as const
export type Label = (typeof LABELS)[number]['value']

export interface ReviewClip extends Clip {
  username: string
  displayName: string
  label: Label | null
  /** 0 to 1, what the take should have scored; null until reviewed. */
  manualScore: number | null
  reviewedAt: string | null
}

async function adminCall<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new Error(UNREACHABLE)
  }
  const payload = await res.json().catch(() => null)
  if (!res.ok) throw new Error(payload?.error ?? UNREACHABLE)
  return payload as T
}

export const listReviewClips = () =>
  adminCall<{ clips: ReviewClip[] }>('GET', '/api/admin/clips').then((p) => p.clips)

export const saveReview = (id: string, label: Label | null, manualScore: number | null) =>
  adminCall<{ label: Label | null; manualScore: number | null; reviewedAt: string | null }>(
    'PATCH',
    `/api/admin/clips/${id}`,
    { label, manualScore },
  )
