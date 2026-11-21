/** Core UI primitives: Button, IconButton, Field, Input, Select, Slider, Chip, Badge, Dialog, Spinner, Empty. */
import { useEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { Icon } from './icons'

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(' ')
}

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger'

export function Button({
  variant = 'secondary',
  size = 'md',
  icon,
  loading,
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant
  size?: 'sm' | 'md' | 'lg'
  icon?: ReactNode
  loading?: boolean
}) {
  const v: Record<Variant, string> = {
    primary: 'bg-accent text-accent-contrast hover:brightness-110 font-semibold',
    secondary: 'bg-surface-3 text-text hover:bg-[#2f3542] border border-border',
    ghost: 'text-muted hover:text-text hover:bg-surface-2',
    danger: 'bg-danger/90 text-white hover:bg-danger'
  }
  const s = { sm: 'h-7 px-2.5 text-xs gap-1.5', md: 'h-8 px-3 gap-2', lg: 'h-10 px-4 text-sm gap-2' }[size]
  return (
    <button
      className={cx(
        'inline-flex items-center justify-center rounded-md whitespace-nowrap transition-colors disabled:opacity-40 disabled:pointer-events-none',
        v[variant],
        s,
        className
      )}
      disabled={loading || rest.disabled}
      {...rest}
    >
      {loading ? <Spinner size={14} /> : icon}
      {children}
    </button>
  )
}

export function IconButton({
  label,
  className,
  active,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string; active?: boolean }) {
  return (
    <button
      aria-label={label}
      title={label}
      className={cx(
        'inline-flex items-center justify-center h-7 w-7 rounded-md text-muted hover:text-text hover:bg-surface-3 disabled:opacity-40 disabled:pointer-events-none',
        active && 'text-accent bg-surface-3',
        className
      )}
      {...rest}
    >
      {children}
    </button>
  )
}

export function Spinner({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" className="animate-spin" aria-label="Loading">
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" fill="none" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" fill="none" strokeLinecap="round" />
    </svg>
  )
}

export function Field({ label, hint, children, className }: { label: string; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <label className={cx('flex flex-col gap-1.5', className)}>
      <span className="text-xs font-medium text-muted">{label}</span>
      {children}
      {hint && <span className="text-[11px] text-faint">{hint}</span>}
    </label>
  )
}

export const inputCls =
  'h-8 rounded-md bg-surface-2 border border-border px-2.5 text-text placeholder:text-faint focus:border-accent outline-none'

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={cx(inputCls, props.className)} />
}

export function Textarea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <textarea
      {...props}
      className={cx(
        'rounded-md bg-surface-2 border border-border px-2.5 py-2 text-text placeholder:text-faint focus:border-accent outline-none resize-y',
        props.className
      )}
    />
  )
}

export function Select({
  value,
  onChange,
  options,
  className,
  disabled,
  ariaLabel
}: {
  value: string
  onChange: (v: string) => void
  options: { value: string; label: string; disabled?: boolean }[]
  className?: string
  disabled?: boolean
  ariaLabel?: string
}) {
  return (
    <select
      aria-label={ariaLabel}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
      className={cx(inputCls, 'pr-7', className)}
    >
      {options.map((o) => (
        <option key={o.value} value={o.value} disabled={o.disabled}>
          {o.label}
        </option>
      ))}
    </select>
  )
}

export function Slider({
  value,
  onChange,
  min,
  max,
  step = 0.01,
  label,
  format,
  className
}: {
  value: number
  onChange: (v: number) => void
  min: number
  max: number
  step?: number
  label: string
  format?: (v: number) => string
  className?: string
}) {
  return (
    <div className={cx('flex items-center gap-2', className)}>
      <span className="text-xs text-muted w-20 shrink-0">{label}</span>
      <input
        type="range"
        aria-label={label}
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="flex-1"
      />
      <span className="mono text-xs text-muted w-12 text-right">{format ? format(value) : value.toFixed(2)}</span>
    </div>
  )
}

export function Chip({
  active,
  onClick,
  children,
  className,
  title
}: {
  active?: boolean
  onClick?: () => void
  children: ReactNode
  className?: string
  title?: string
}) {
  return (
    <button
      type="button"
      title={title}
      onClick={onClick}
      className={cx(
        'h-6 px-2.5 rounded-full text-xs border transition-colors',
        active ? 'bg-accent/15 border-accent text-accent' : 'bg-surface-2 border-border text-muted hover:text-text',
        className
      )}
    >
      {children}
    </button>
  )
}

export function Badge({ tone = 'neutral', children, title }: { tone?: 'neutral' | 'accent' | 'success' | 'warning' | 'danger' | 'info'; children: ReactNode; title?: string }) {
  const tones = {
    neutral: 'bg-surface-3 text-muted',
    accent: 'bg-accent/15 text-accent',
    success: 'bg-success/15 text-success',
    warning: 'bg-warning/15 text-warning',
    danger: 'bg-danger/15 text-danger',
    info: 'bg-info/15 text-info'
  }
  return (
    <span title={title} className={cx('inline-flex items-center h-5 px-1.5 rounded text-[11px] font-medium', tones[tone])}>
      {children}
    </span>
  )
}

export function Dialog({
  open,
  onClose,
  title,
  children,
  footer,
  width = 520
}: {
  open: boolean
  onClose: () => void
  title: string
  children: ReactNode
  footer?: ReactNode
  width?: number
}) {
  const ref = useRef<HTMLDivElement>(null)
  const bodyRef = useRef<HTMLDivElement>(null)
  // callers pass a new onClose on every render; keep the latest without re-running the open effect, which would
  // otherwise steal focus on every keystroke typed into the dialog
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') onCloseRef.current()
    }
    window.addEventListener('keydown', onKey)
    // initial focus once, on open: keep an autoFocus field, else the first field in the body (never the Close button)
    if (!ref.current?.contains(document.activeElement)) {
      const body = bodyRef.current
      const target =
        body?.querySelector<HTMLElement>('input:not([type=hidden]):not([disabled]),textarea:not([disabled]),select:not([disabled])') ??
        body?.querySelector<HTMLElement>('button:not([disabled])')
      target?.focus()
    }
    return () => window.removeEventListener('keydown', onKey)
  }, [open])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onMouseDown={onClose}>
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="bg-surface border border-border rounded-lg shadow-2xl max-h-[88vh] flex flex-col"
        style={{ width }}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-4 h-11 border-b border-border">
          <h2 className="text-sm font-semibold">{title}</h2>
          <IconButton label="Close" onClick={onClose}>
            <Icon.X />
          </IconButton>
        </div>
        <div ref={bodyRef} className="p-4 overflow-auto">
          {children}
        </div>
        {footer && <div className="px-4 py-3 border-t border-border flex justify-end gap-2">{footer}</div>}
      </div>
    </div>
  )
}

export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = 'Delete',
  onConfirm,
  onClose
}: {
  open: boolean
  title: string
  message: ReactNode
  confirmLabel?: string
  onConfirm: () => void
  onClose: () => void
}) {
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={title}
      width={420}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="danger"
            onClick={() => {
              onConfirm()
              onClose()
            }}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="text-sm text-muted">{message}</div>
    </Dialog>
  )
}

export function Empty({ icon, title, children, action }: { icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center text-center gap-3 py-16 px-6">
      {icon && <div className="text-faint">{icon}</div>}
      <div className="text-sm font-semibold">{title}</div>
      {children && <div className="text-muted max-w-md">{children}</div>}
      {action}
    </div>
  )
}

export function ErrorBox({ title = 'Something went wrong', message, onRetry }: { title?: string; message: string; onRetry?: () => void }) {
  return (
    <div className="rounded-md border border-danger/40 bg-danger/10 p-3 text-sm flex gap-3 items-start">
      <Icon.Alert className="text-danger shrink-0 mt-0.5" />
      <div className="flex-1 min-w-0">
        <div className="font-medium">{title}</div>
        <div className="text-muted break-words whitespace-pre-wrap">{message}</div>
        <div className="flex gap-2 mt-2">
          {onRetry && (
            <Button size="sm" onClick={onRetry} icon={<Icon.Refresh size={13} />}>
              Retry
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={() => void navigator.clipboard.writeText(message)} icon={<Icon.Copy size={13} />}>
            Copy details
          </Button>
        </div>
      </div>
    </div>
  )
}

export function Progress({ value, className }: { value: number; className?: string }) {
  return (
    <div className={cx('h-1.5 rounded-full bg-surface-3 overflow-hidden', className)}>
      <div className="h-full bg-accent transition-[width]" style={{ width: `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%` }} />
    </div>
  )
}

export function Section({ title, actions, children, className }: { title: string; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx('rounded-lg border border-border bg-surface', className)}>
      <header className="flex items-center justify-between px-4 h-10 border-b border-border">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">{title}</h3>
        <div className="flex gap-2">{actions}</div>
      </header>
      <div className="p-4">{children}</div>
    </section>
  )
}

export function fmtMs(ms: number | null | undefined, withMs = false): string {
  if (ms == null || Number.isNaN(ms)) return '–'
  const neg = ms < 0
  const t = Math.abs(ms)
  const h = Math.floor(t / 3_600_000)
  const m = Math.floor((t % 3_600_000) / 60_000)
  const s = Math.floor((t % 60_000) / 1000)
  const frac = Math.floor((t % 1000) / 10)
  const core = h > 0 ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`
  return (neg ? '-' : '') + core + (withMs ? `.${String(frac).padStart(2, '0')}` : '')
}
