import { useUi } from '../../stores/ui'
import { Button } from '../../components/ui'

export default function FirstRunWizard() {
  const navigate = useUi((s) => s.navigate)
  return (
    <div className="h-full flex items-center justify-center">
      <div className="flex flex-col gap-4 items-center">
        <div className="text-lg font-semibold">Welcome to Podsmith</div>
        <Button
          variant="primary"
          onClick={async () => {
            await window.podsmith.setFirstRunDone(true)
            navigate({ name: 'home' })
          }}
        >
          Continue
        </Button>
      </div>
    </div>
  )
}
