import { useEffect, useRef, useState } from 'react'
import WaveSurfer from 'wavesurfer.js'
import RegionsPlugin, { type Region } from 'wavesurfer.js/dist/plugins/regions.esm.js'
import { Icon } from './icons'
import { IconButton, cx } from './ui'

interface Props {
  url: string | undefined
  height?: number
  color?: string
  progressColor?: string
  region?: { start: number; end: number } | null
  onRegionChange?: (r: { start: number; end: number }) => void
  className?: string
  label?: string
  compact?: boolean
}

/** Waveform with play/pause and optional draggable region (used for anchor selection). */
export function Waveform({ url, height = 64, color = '#3a4252', progressColor = 'var(--accent)', region, onRegionChange, className, label, compact }: Props) {
  const ref = useRef<HTMLDivElement>(null)
  const ws = useRef<WaveSurfer | null>(null)
  const regions = useRef<ReturnType<typeof RegionsPlugin.create> | null>(null)
  const regionRef = useRef<Region | null>(null)
  const [playing, setPlaying] = useState(false)
  const [ready, setReady] = useState(false)
  const onChange = useRef(onRegionChange)
  onChange.current = onRegionChange

  useEffect(() => {
    if (!ref.current || !url) return
    const progress = progressColor.startsWith('var(')
      ? getComputedStyle(document.documentElement).getPropertyValue(progressColor.slice(4, -1)).trim()
      : progressColor
    const rp = RegionsPlugin.create()
    const w = WaveSurfer.create({
      container: ref.current,
      height,
      waveColor: color,
      progressColor: progress || '#f5a524',
      cursorColor: '#e7e9ee',
      barWidth: 2,
      barGap: 1,
      barRadius: 1,
      normalize: true,
      url,
      plugins: [rp]
    })
    ws.current = w
    regions.current = rp
    w.on('ready', () => setReady(true))
    w.on('play', () => setPlaying(true))
    w.on('pause', () => setPlaying(false))
    w.on('finish', () => setPlaying(false))
    rp.on('region-updated', (r) => onChange.current?.({ start: r.start, end: r.end }))
    return () => {
      w.destroy()
      ws.current = null
      regionRef.current = null
      setReady(false)
    }
  }, [url, height, color, progressColor])

  useEffect(() => {
    if (!ready || !regions.current) return
    if (!region) {
      regionRef.current?.remove()
      regionRef.current = null
      return
    }
    if (regionRef.current) {
      regionRef.current.setOptions({ start: region.start, end: region.end })
    } else {
      regionRef.current = regions.current.addRegion({
        start: region.start,
        end: region.end,
        color: 'rgba(245,165,36,0.18)',
        drag: Boolean(onRegionChange),
        resize: Boolean(onRegionChange)
      })
    }
  }, [ready, region, onRegionChange])

  return (
    <div className={cx('flex items-center gap-2', className)}>
      <IconButton
        label={playing ? `Pause ${label ?? 'audio'}` : `Play ${label ?? 'audio'}`}
        disabled={!ready}
        onClick={() => {
          if (regionRef.current && !playing) regionRef.current.play()
          else void ws.current?.playPause()
        }}
        className={compact ? 'h-6 w-6' : undefined}
      >
        {playing ? <Icon.Pause size={14} /> : <Icon.Play size={14} />}
      </IconButton>
      <div ref={ref} className="flex-1 min-w-0" aria-label={label ?? 'Waveform'} />
      {!url && <div className="flex-1 text-xs text-faint">No audio</div>}
    </div>
  )
}
