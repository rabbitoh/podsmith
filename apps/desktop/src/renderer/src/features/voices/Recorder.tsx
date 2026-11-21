import { useEffect, useRef, useState } from 'react'
import { Icon } from '../../components/icons'
import { Button, cx } from '../../components/ui'

const PROMPTS = [
  'G’day! My name is ___, and I’m recording a sample of my voice for Podsmith today.',
  'We drove from Melbourne to Sydney last arvo, stopping for a pie and a flat white along the way.',
  'Honestly, I couldn’t believe it — the whole thing sold out in under three minutes!',
  'Can you tell me what time the barbecue starts on Saturday?',
  'The quick brown fox jumps over the lazy dog, while the kookaburra laughs in the gum tree.',
  'Fourteen, twenty-seven, ninety-nine, and one hundred and fifty-three thousand.',
  'I think the most important thing is to stay curious and keep asking good questions.',
  'Well… that’s a fair point. Let me think about it for a second, and I’ll get back to you.'
]

interface Props {
  onDone: (file: File) => void
}

/** Guided microphone recorder (48 kHz, browser DSP off) with live level meter and clip warning. */
export function Recorder({ onDone }: Props) {
  const [state, setState] = useState<'idle' | 'recording' | 'done'>('idle')
  const [prompt, setPrompt] = useState(0)
  const [level, setLevel] = useState(0)
  const [clipped, setClipped] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [blobUrl, setBlobUrl] = useState<string | null>(null)
  const rec = useRef<MediaRecorder | null>(null)
  const chunks = useRef<Blob[]>([])
  const stream = useRef<MediaStream | null>(null)
  const raf = useRef(0)
  const started = useRef(0)

  useEffect(
    () => () => {
      cancelAnimationFrame(raf.current)
      stream.current?.getTracks().forEach((t) => t.stop())
    },
    []
  )

  const start = async (): Promise<void> => {
    setError(null)
    setClipped(false)
    try {
      const s = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, sampleRate: 48000, channelCount: 1 }
      })
      stream.current = s
      const ctx = new AudioContext({ sampleRate: 48000 })
      const src = ctx.createMediaStreamSource(s)
      const an = ctx.createAnalyser()
      an.fftSize = 2048
      src.connect(an)
      const buf = new Float32Array(an.fftSize)
      const loop = (): void => {
        an.getFloatTimeDomainData(buf)
        let peak = 0
        for (const v of buf) peak = Math.max(peak, Math.abs(v))
        setLevel(peak)
        if (peak > 0.985) setClipped(true)
        setSeconds((Date.now() - started.current) / 1000)
        raf.current = requestAnimationFrame(loop)
      }
      const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : 'audio/webm'
      const mr = new MediaRecorder(s, { mimeType: mime, audioBitsPerSecond: 256000 })
      chunks.current = []
      mr.ondataavailable = (e) => e.data.size && chunks.current.push(e.data)
      mr.onstop = () => {
        cancelAnimationFrame(raf.current)
        void ctx.close()
        s.getTracks().forEach((t) => t.stop())
        const blob = new Blob(chunks.current, { type: mime })
        setBlobUrl(URL.createObjectURL(blob))
        setState('done')
        onDone(new File([blob], `recording-${Date.now()}.webm`, { type: mime }))
      }
      rec.current = mr
      started.current = Date.now()
      mr.start(250)
      setState('recording')
      setPrompt(0)
      raf.current = requestAnimationFrame(loop)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Microphone unavailable')
    }
  }

  const stop = (): void => rec.current?.stop()

  return (
    <div className="flex flex-col gap-4">
      <div className="rounded-lg border border-border bg-surface-2 p-5 min-h-[120px] flex flex-col justify-center">
        <div className="text-xs text-muted mb-2">
          Prompt {prompt + 1} of {PROMPTS.length} — read naturally, as if talking to a friend
        </div>
        <div className="text-lg leading-relaxed">{PROMPTS[prompt]}</div>
      </div>
      <div className="flex items-center gap-3">
        <div className="flex-1 h-2.5 rounded-full bg-surface-3 overflow-hidden" aria-label="Input level">
          <div
            className={cx('h-full transition-[width] duration-75', level > 0.9 ? 'bg-danger' : level > 0.5 ? 'bg-warning' : 'bg-success')}
            style={{ width: `${Math.min(100, Math.round(level * 100))}%` }}
          />
        </div>
        <span className="mono text-xs text-muted w-14 text-right">{state === 'recording' ? `${seconds.toFixed(0)} s` : ''}</span>
      </div>
      {clipped && (
        <div className="text-xs text-danger flex items-center gap-1.5">
          <Icon.Alert size={13} /> Your input is clipping — move back from the mic or lower the input gain, then retake.
        </div>
      )}
      {error && <div className="text-sm text-danger">{error}</div>}
      <div className="flex gap-2">
        {state !== 'recording' ? (
          <Button variant="primary" icon={<Icon.Record size={12} className="text-danger" />} onClick={() => void start()}>
            {state === 'done' ? 'Record again' : 'Start recording'}
          </Button>
        ) : (
          <>
            <Button onClick={() => setPrompt((p) => Math.max(0, p - 1))} disabled={prompt === 0}>
              Previous prompt
            </Button>
            <Button onClick={() => setPrompt((p) => Math.min(PROMPTS.length - 1, p + 1))} disabled={prompt === PROMPTS.length - 1}>
              Next prompt
            </Button>
            <div className="flex-1" />
            <Button variant="danger" icon={<Icon.Stop size={12} />} onClick={stop}>
              Stop
            </Button>
          </>
        )}
      </div>
      {blobUrl && state === 'done' && <audio src={blobUrl} controls className="w-full" />}
      <p className="text-xs text-faint">Tip: a quiet room and 30–90 seconds of natural speech give the best clone. Browser noise suppression is disabled so the clone keeps your real voice.</p>
    </div>
  )
}
