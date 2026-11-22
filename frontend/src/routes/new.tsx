import { createFileRoute } from '@tanstack/react-router'
import { NewPage } from '@/pages/app/task'

export const Route = createFileRoute('/new')({
  component: NewPage,
})
