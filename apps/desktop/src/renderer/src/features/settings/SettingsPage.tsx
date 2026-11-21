import { useState } from 'react'
import { cx } from '../../components/ui'
import { useUi } from '../../stores/ui'
import { EnginesPanel } from './EnginesPanel'
import { GeneralPanel } from './GeneralPanel'
import { LlmPanel } from './LlmPanel'
import { DiagnosticsPanel } from './DiagnosticsPanel'

const TABS = [
  { id: 'engines', label: 'Engines' },
  { id: 'general', label: 'General & audio' },
  { id: 'llm', label: 'AI script writer' },
  { id: 'diagnostics', label: 'Diagnostics' }
]

export default function SettingsPage({ tab }: { tab?: string }) {
  const [active, setActive] = useState(tab ?? 'engines')
  const navigate = useUi((s) => s.navigate)
  return (
    <div className="flex-1 min-h-0 flex">
      <aside className="w-52 border-r border-border p-3 flex flex-col gap-1">
        <h1 className="text-base font-semibold px-2 pb-3">Settings</h1>
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => {
              setActive(t.id)
              navigate({ name: 'settings', tab: t.id })
            }}
            className={cx('text-left px-2 py-1.5 rounded-md', active === t.id ? 'bg-surface-2 text-text' : 'text-muted hover:text-text')}
          >
            {t.label}
          </button>
        ))}
      </aside>
      <div className="flex-1 overflow-auto p-6">
        {active === 'engines' && <EnginesPanel />}
        {active === 'general' && <GeneralPanel />}
        {active === 'llm' && <LlmPanel />}
        {active === 'diagnostics' && <DiagnosticsPanel />}
      </div>
    </div>
  )
}
