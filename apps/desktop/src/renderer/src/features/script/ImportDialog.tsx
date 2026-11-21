import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import { useSpeakers, useVoices } from '../../api/hooks'
import type { ImportPreview } from '../../api/types'
import { Badge, Button, Dialog, ErrorBox, Select, Textarea } from '../../components/ui'
import { toast } from '../../stores/ui'

const EXAMPLE = `# Chapter: Cold open
MIA: G'day and welcome back to the show.
JACK (excited, 0.8): No way, you actually did it? [laugh]
MIA (bc): yeah
JACK (over -300ms): Hang on—
MIA: [slower, deliberate] Okay. [pause] Let's start at the beginning.
{pause: 1s}
MIA: So… where do we start?`

export function ImportDialog({ pid, open, onClose, afterId, hasLines }: { pid: string; open: boolean; onClose: () => void; afterId: string | null; hasLines: boolean }) {
  const qc = useQueryClient()
  const voices = useVoices()
  const speakers = useSpeakers(pid)
  const [text, setText] = useState('')
  const [filename, setFilename] = useState<string | null>(null)
  const [fileData, setFileData] = useState<File | null>(null)
  const [preview, setPreview] = useState<(ImportPreview & { line_total: number }) | null>(null)
  const [mapping, setMapping] = useState<Record<string, { speaker_id?: string; voice_id?: string }>>({})
  const [replace, setReplace] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const reset = (): void => {
    setText('')
    setFilename(null)
    setFileData(null)
    setPreview(null)
    setMapping({})
    setError(null)
  }

  const send = async (commit: boolean): Promise<void> => {
    setBusy(true)
    setError(null)
    try {
      const fd = new FormData()
      if (fileData) fd.append('file', fileData)
      else fd.append('content', text)
      fd.append('commit', String(commit))
      fd.append('replace', String(replace))
      if (afterId && !replace) fd.append('after_id', afterId)
      fd.append('mapping', JSON.stringify(mapping))
      const res = await api.upload<ImportPreview & { line_total: number; inserted?: number }>(`/projects/${pid}/import-script`, fd)
      if (commit) {
        toast.success(`Imported ${res.inserted} lines`)
        void qc.invalidateQueries({ queryKey: ['project', pid] })
        reset()
        onClose()
      } else setPreview(res)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Import script"
      width={720}
      footer={
        preview ? (
          <>
            <Button onClick={() => setPreview(null)}>Back</Button>
            <Button variant="primary" loading={busy} onClick={() => void send(true)}>
              Import {preview.line_total} lines
            </Button>
          </>
        ) : (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button variant="primary" loading={busy} disabled={!text.trim() && !fileData} onClick={() => void send(false)}>
              Preview
            </Button>
          </>
        )
      }
    >
      {!preview ? (
        <div className="flex flex-col gap-3">
          <p className="text-sm text-muted">
            Paste a script (<span className="mono">NAME: text</span> per line) or choose a .txt, .md or .docx file. Directions like{' '}
            <span className="mono">(excited, 0.8)</span>, tags like <span className="mono">[laugh]</span>, cues like <span className="mono">[slower, deliberate]</span>, <span className="mono">(over -300ms)</span>,{' '}
            <span className="mono">(bc)</span>, <span className="mono"># Chapter</span> and <span className="mono">{'{pause: 1s}'}</span> are understood.
          </p>
          <Textarea rows={12} value={text} onChange={(e) => { setText(e.target.value); setFileData(null); setFilename(null) }} placeholder={EXAMPLE} className="mono text-xs" />
          <div className="flex items-center gap-3">
            <label className="text-sm">
              <input
                type="file"
                accept=".txt,.md,.markdown,.docx"
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) {
                    setFileData(f)
                    setFilename(f.name)
                    setText('')
                  }
                }}
              />
            </label>
            {filename && <Badge>{filename}</Badge>}
          </div>
          {hasLines && (
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} />
              Replace the current script (otherwise lines are inserted {afterId ? 'after the selected line' : 'at the end'})
            </label>
          )}
          {error && <ErrorBox message={error} />}
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          {preview.warnings.length > 0 && (
            <div className="rounded-md border border-warning/40 bg-warning/10 p-2 text-xs max-h-28 overflow-auto">
              {preview.warnings.map((w, i) => (
                <div key={i}>
                  Line {w.line}: {w.message}
                </div>
              ))}
            </div>
          )}
          {preview.mapping_needed.length > 0 && (
            <div className="flex flex-col gap-2">
              <div className="text-sm font-medium">New speakers found — map them to your cast or create them</div>
              {preview.mapping_needed.map((name) => (
                <div key={name} className="flex items-center gap-2">
                  <span className="w-32 font-semibold truncate">{name}</span>
                  <Select
                    className="flex-1"
                    value={mapping[name]?.speaker_id ? `s:${mapping[name].speaker_id}` : mapping[name]?.voice_id ? `v:${mapping[name].voice_id}` : ''}
                    onChange={(v) =>
                      setMapping({ ...mapping, [name]: v.startsWith('s:') ? { speaker_id: v.slice(2) } : v.startsWith('v:') ? { voice_id: v.slice(2) } : {} })
                    }
                    options={[
                      { value: '', label: 'Create new speaker (no voice yet)' },
                      ...(speakers.data ?? []).map((s) => ({ value: `s:${s.id}`, label: `Map to existing: ${s.name}` })),
                      ...(voices.data ?? []).map((v) => ({ value: `v:${v.id}`, label: `New speaker with voice: ${v.name}` }))
                    ]}
                  />
                </div>
              ))}
            </div>
          )}
          <div className="text-xs text-muted">Speakers: {preview.speakers_detected.join(', ') || '—'}</div>
          <div className="max-h-64 overflow-auto rounded-md border border-border">
            {preview.lines.slice(0, 200).map((l, i) => (
              <div key={i} className="flex gap-2 px-2 py-1 text-xs border-b border-border/50">
                <Badge>{l.kind}</Badge>
                <span className="font-semibold w-24 truncate">{l.speaker}</span>
                <span className="flex-1 truncate">{l.text}</span>
              </div>
            ))}
          </div>
          {error && <ErrorBox message={error} />}
        </div>
      )}
    </Dialog>
  )
}
