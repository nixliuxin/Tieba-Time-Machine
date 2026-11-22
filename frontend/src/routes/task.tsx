import { createFileRoute } from '@tanstack/react-router'
import { TaskPage } from '@/pages/app/task'

export const Route = createFileRoute('/task')({
  component: TaskPage,
})
