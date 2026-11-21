import { useSettings } from './queries'

/** The mock engine is visible in dev builds, or when the `show_mock_engine` setting is on (e2e tests). */
export function useShowMock(): boolean {
  const s = useSettings()
  return import.meta.env.DEV || Boolean(s.data?.show_mock_engine)
}
