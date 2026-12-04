import { useEffect, useRef, useState, type RefObject } from 'react'
import { drawFaceCrop, FACE_PIXELS } from './components/FaceCutout'
import { getSignals, sendSignal, type Signal } from './duelApi'
import type { FaceBox } from './useHeadGuide'

// Face cam: each player's face cutout as live video, straight between the two browsers (WebRTC).
// The duel server only passes the setup messages along (offer, answer, ICE candidates).
//
// - Only the square face crop is sent, never the whole camera picture.
// - The browsers connect only once both players have switched face cam on, because a direct
//   connection shows each side the other's IP address. After that the link stays up for the
//   duel; switching off stops sending (replaceTrack(null)) and the opponent sees the dog again.
// - STUN only, no relay (TURN): on strict networks the two browsers can't reach each other and
//   status ends up 'failed'. shortcut: add a TURN server to ICE_SERVERS if that's common.

const ICE_SERVERS: RTCIceServer[] = [{ urls: 'stun:stun.l.google.com:19302' }]
const SIGNAL_POLL_MS = 700
const FPS = 15

export type FaceLinkStatus = 'off' | 'connecting' | 'on' | 'failed'

export function useFaceLink({
  duelId,
  playerId,
  opponentId,
  bothOn,
  sending,
  video,
  faceRef,
}: {
  duelId: string | null
  playerId: string
  opponentId: string | null
  /** Both players have face cam on (from the duel view). Starts the connection. */
  bothOn: boolean
  /** Your own switch: whether frames go out. */
  sending: boolean
  video: HTMLVideoElement | null
  faceRef: RefObject<FaceBox | null>
}): { remote: HTMLVideoElement | null; status: FaceLinkStatus } {
  const [link, setLink] = useState<{ pc: RTCPeerConnection; track: MediaStreamTrack; remote: HTMLVideoElement } | null>(
    null,
  )
  const [status, setStatus] = useState<FaceLinkStatus>('off')
  // The draw loop reads the camera through a ref, so a camera restart doesn't drop the call.
  const videoRef = useRef(video)
  useEffect(() => {
    videoRef.current = video
  }, [video])

  // Connect once per duel, the first time both switches are on; the link then lasts until the duel changes.
  const [armedFor, setArmedFor] = useState<string | null>(null)
  if (bothOn && duelId && opponentId && video && armedFor !== duelId) setArmedFor(duelId)
  const armed = armedFor != null && armedFor === duelId
  useEffect(() => {
    if (!armed || !duelId || !opponentId) return
    let stopped = false

    // Your face crop, drawn into its own canvas and sent as a video track.
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = FACE_PIXELS
    const ctx = canvas.getContext('2d')!
    let raf = 0
    const draw = () => {
      raf = requestAnimationFrame(draw)
      if (videoRef.current) drawFaceCrop(ctx, videoRef.current, faceRef.current) // no face in view: the last frame stays
    }
    raf = requestAnimationFrame(draw)
    const track = canvas.captureStream(FPS).getVideoTracks()[0]

    const remote = document.createElement('video')
    remote.muted = true
    remote.playsInline = true

    const pc = new RTCPeerConnection({ iceServers: ICE_SERVERS })
    pc.addTrack(track)
    pc.ontrack = (e) => {
      remote.srcObject = e.streams[0] ?? new MediaStream([e.track])
      void remote.play().catch(() => {})
    }
    pc.onicecandidate = (e) => {
      if (e.candidate) void sendSignal(duelId, playerId, 'ice', e.candidate.toJSON()).catch(() => {})
    }
    pc.onconnectionstatechange = () => {
      if (stopped) return
      if (pc.connectionState === 'connected') setStatus('on')
      else if (pc.connectionState === 'failed') setStatus('failed')
    }
    setStatus('connecting')
    setLink({ pc, track, remote })

    // Fixed roles, so there's no offer collision: the lower player id offers.
    const offerer = playerId < opponentId
    if (offerer) {
      void pc
        .createOffer()
        .then((offer) => pc.setLocalDescription(offer))
        .then(() => sendSignal(duelId, playerId, 'offer', pc.localDescription))
        .catch(() => !stopped && setStatus('failed'))
    }

    // Read the opponent's messages until connected. ICE that arrives before the offer/answer waits.
    let after = 0
    const early: RTCIceCandidateInit[] = []
    const handle = async (s: Signal) => {
      if (s.kind === 'offer' && !offerer) {
        await pc.setRemoteDescription(s.data as RTCSessionDescriptionInit)
        await pc.setLocalDescription(await pc.createAnswer())
        await sendSignal(duelId, playerId, 'answer', pc.localDescription)
      } else if (s.kind === 'answer' && offerer) {
        await pc.setRemoteDescription(s.data as RTCSessionDescriptionInit)
      } else if (s.kind === 'ice') {
        if (pc.remoteDescription) await pc.addIceCandidate(s.data as RTCIceCandidateInit)
        else early.push(s.data as RTCIceCandidateInit)
        return
      } else return
      for (const c of early.splice(0)) await pc.addIceCandidate(c)
    }
    const poll = setInterval(async () => {
      if (pc.connectionState === 'connected' || pc.connectionState === 'failed') return clearInterval(poll)
      try {
        for (const s of await getSignals(duelId, playerId, after)) {
          after = s.seq
          await handle(s)
        }
      } catch {
        // A dropped poll or a bad candidate: try again next tick.
      }
    }, SIGNAL_POLL_MS)

    return () => {
      stopped = true
      clearInterval(poll)
      cancelAnimationFrame(raf)
      track.stop()
      pc.close()
      remote.srcObject = null
      setLink(null)
      setStatus('off')
    }
  }, [armed, duelId, opponentId, playerId, faceRef])

  // Your switch: stop or resume sending without renegotiating.
  useEffect(() => {
    const sender = link?.pc.getSenders()[0]
    if (sender) void sender.replaceTrack(sending ? link!.track : null).catch(() => {})
  }, [link, sending])

  return { remote: status === 'on' ? (link?.remote ?? null) : null, status }
}
