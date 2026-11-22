import { createFileRoute } from '@tanstack/react-router'
import SettingsPage from '@/pages/app/settings'

export const Route = createFileRoute('/settings')({
  component: SettingsPage,
})
