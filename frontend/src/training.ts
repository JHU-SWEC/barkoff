// Likeness training for admins (backend/training.py). Every call returns the same overview.

export interface HeldOut {
  clips: number
  /** Share of held-out clips where passing the likeness gate matches the label. */
  currentAgreement: number
  newAgreement: number
  /** Mean distance between likeness and the label's target (0 to 1). */
  currentError: number
  newError: number
}

export interface Model {
  id: number
  createdAt: string
  active: boolean
  /** False when scoring settings changed since it was trained: it can't be activated. */
  usable: boolean
  metrics: { heldOut: HeldOut; playerClips: number; playerBarks: number; benchmarkClips: number; humanWeight: number }
}

export interface TrainingOverview {
  status: { running: boolean; step: string | null; error: string | null; finishedAt: number | null }
  counts: Record<string, number>
  minPerClass: number
  models: Model[]
}

const UNREACHABLE = 'The server isn’t reachable. Start it with python backend/server.py.'

async function call(method: string, path: string): Promise<TrainingOverview> {
  let res: Response
  try {
    res = await fetch(path, { method })
  } catch {
    throw new Error(UNREACHABLE)
  }
  const payload = await res.json().catch(() => null)
  if (!res.ok) throw new Error(payload?.error ?? UNREACHABLE)
  return payload as TrainingOverview
}

export const getTraining = () => call('GET', '/api/admin/training')
export const startTraining = () => call('POST', '/api/admin/training')
export const activateModel = (id: number | null) =>
  call('POST', id == null ? '/api/admin/training/off' : `/api/admin/training/${id}/activate`)
