import { useUi } from '../stores/ui'
import { Icon } from './icons'
import { cx } from './ui'

export function Toasts() {
  const toasts = useUi((s) => s.toasts)
  const dismiss = useUi((s) => s.dismiss)
  return (
    <div className="fixed bottom-10 right-4 z-[60] flex flex-col gap-2 w-[360px]" aria-live="polite">
      {toasts.map((t) => (
        <div
          key={t.id}
          className={cx(
            'rounded-md border bg-surface-2 shadow-xl px-3 py-2.5 flex gap-2.5 items-start',
            t.kind === 'error' && 'border-danger/50',
            t.kind === 'success' && 'border-success/40',
            t.kind === 'warning' && 'border-warning/40',
            t.kind === 'info' && 'border-border'
          )}
        >
          {t.kind === 'error' ? (
            <Icon.Alert className="text-danger mt-0.5 shrink-0" />
          ) : t.kind === 'success' ? (
            <Icon.Check className="text-success mt-0.5 shrink-0" />
          ) : t.kind === 'warning' ? (
            <Icon.Alert className="text-warning mt-0.5 shrink-0" />
          ) : (
            <Icon.Info className="text-info mt-0.5 shrink-0" />
          )}
          <div className="flex-1 min-w-0">
            <div className="text-[13px]">{t.message}</div>
            {t.detail && <div className="text-xs text-muted mt-0.5 break-words">{t.detail}</div>}
          </div>
          <button aria-label="Dismiss" className="text-faint hover:text-text" onClick={() => dismiss(t.id)}>
            <Icon.X size={14} />
          </button>
        </div>
      ))}
    </div>
  )
}
