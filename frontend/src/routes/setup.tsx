import { createFileRoute } from '@tanstack/react-router'
import SetupPage from '@/pages/app/setup'

export const Route = createFileRoute('/setup')({
  component: SetupPage,
  validateSearch: (search: Record<string, unknown>): { first?: boolean; next?: 'new' } => ({
    first: search.first === true || search.first === 'true' || search.first === 1 || undefined,
    next: search.next === 'new' ? 'new' : undefined,
  }),
})
