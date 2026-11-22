// Shared layout pieces for the desktop-app pages (setup, settings, new archive).
import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import { getAppStatus } from '@/lib/app-api'

export function useAppStatus(refetchInterval?: number | false) {
  return useQuery({
    queryKey: ['app-status'],
    queryFn: getAppStatus,
    refetchInterval,
    retry: false,
  })
}

/** Label for the link back to the start screen: 我的存档 in the desktop app, 首页 otherwise. */
export function useHomeLabel(): string {
  const { data } = useAppStatus()
  return data ? '我的存档' : '首页'
}

export function ConfirmDialog({
  title,
  body,
  confirm,
  onConfirm,
  onCancel,
  busy,
}: {
  title: string
  body: ReactNode
  confirm: string
  onConfirm: () => void
  onCancel: () => void
  busy?: boolean
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 px-[20px]" role="dialog" aria-modal="true">
      <div className="w-full max-w-[420px] rounded-[8px] bg-white p-[22px] shadow-[0_8px_32px_rgba(0,0,0,0.18)]">
        <h3 className="text-[16px] leading-[1.4] font-bold text-[#18191C]">{title}</h3>
        <div className="mt-[8px] text-[13px] leading-[21px] text-[#606266]">{body}</div>
        <div className="mt-[18px] flex justify-end gap-[8px]">
          <SecondaryButton onClick={onCancel} disabled={busy}>
            取消
          </SecondaryButton>
          <button
            type="button"
            onClick={onConfirm}
            disabled={busy}
            className="rounded-[4px] bg-[#f04438] px-[16px] py-[7px] text-[13px] font-medium text-white hover:bg-[#f2675d] disabled:opacity-50"
          >
            {confirm}
          </button>
        </div>
      </div>
    </div>
  )
}

export function AppPage({ title, back = true, children }: { title: string; back?: boolean; children: ReactNode }) {
  return (
    <div className="min-h-screen bg-[#F6F6F8]">
      <header className="sticky top-0 z-20 flex items-center gap-[14px] border-b border-[#e4e6eb] bg-white px-[24px] py-[10px]">
        {back && (
          <>
            <Link to="/" className="text-[13px] font-medium text-[#4096ff] hover:underline">
              ← 返回我的存档
            </Link>
            <div className="h-[16px] w-[1px] bg-[#ddd]" />
          </>
        )}
        <h1 className="leading-[1.4] text-[16px] font-bold text-[#333]">{title}</h1>
      </header>
      <div className="mx-auto max-w-[720px] px-[20px] py-[28px]">{children}</div>
    </div>
  )
}

export function Card({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-[8px] border border-[#e4e6eb] bg-white p-[24px] ${className}`}>{children}</div>
}

export function PrimaryButton({
  children,
  className = '',
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...props}
      className={`shrink-0 rounded-[4px] bg-[#4096ff] px-[18px] py-[8px] text-[14px] font-medium text-white hover:bg-[#66b1ff] disabled:cursor-not-allowed disabled:opacity-50 ${className}`}
    >
      {children}
    </button>
  )
}

export function SecondaryButton({
  children,
  className = '',
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...props}
      className={`shrink-0 rounded-[4px] border border-[#dcdfe6] bg-white px-[14px] py-[7px] text-[13px] text-[#606266] hover:border-[#4096ff] hover:text-[#4096ff] disabled:cursor-not-allowed disabled:opacity-50 ${className}`}
    >
      {children}
    </button>
  )
}

export function Notice({ tone = 'info', children }: { tone?: 'info' | 'warn' | 'error' | 'ok'; children: ReactNode }) {
  const tones = {
    info: 'border-[#d9e8ff] bg-[#f4f8ff] text-[#3a5a8c]',
    warn: 'border-[#ffe7ba] bg-[#fffbf0] text-[#8a5a00]',
    error: 'border-[#ffd6d6] bg-[#fff5f5] text-[#b42318]',
    ok: 'border-[#cdebd5] bg-[#f3fbf5] text-[#1f6f3a]',
  }
  return <div className={`rounded-[6px] border px-[14px] py-[10px] text-[13px] leading-[20px] ${tones[tone]}`}>{children}</div>
}

export function ProgressBar({ value, max }: { value: number; max: number | null }) {
  const pct = max && max > 0 ? Math.min(100, (value / max) * 100) : null
  return (
    <div className="h-[6px] w-full overflow-hidden rounded-full bg-[#eef0f3]">
      {pct === null ? (
        <div className="h-full w-1/3 animate-pulse rounded-full bg-[#9cc3ff]" />
      ) : (
        <div className="h-full rounded-full bg-[#4096ff] transition-[width] duration-500" style={{ width: `${pct}%` }} />
      )}
    </div>
  )
}
