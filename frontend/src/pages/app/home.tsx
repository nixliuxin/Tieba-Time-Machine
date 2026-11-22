// 我的存档: the desktop app's start screen. Every archive in the archives folder (and
// in folders added with 打开其他存档…) with its status and actions.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from '@tanstack/react-router'
import { useEffect, useState } from 'react'
import { ConfirmDialog, PrimaryButton, SecondaryButton } from '@/components/tieba/app-shell'
import { type Forum, addSource, encodeForumKey, removeSource } from '@/lib/api'
import {
  type AppStatus,
  type JobProgress,
  type OtherSource,
  type UnfinishedJob,
  deleteArchive,
  getCurrentJob,
  getOtherSources,
  getUnfinishedJobs,
  openFolder,
  pickFolder,
  relocateSource,
  startJob,
} from '@/lib/app-api'
import { SKIP_SETUP_KEY } from '@/pages/app/setup'

type Status = 'complete' | 'unfinished' | 'running'

interface Row {
  key: string
  name: string // forum or user name, without 吧
  isUser: boolean
  folder: string // archive (or raw) folder on disk
  forum?: Forum
  unfinished?: UnfinishedJob
  status: Status
}

export default function AppHome({ app, forums }: { app: AppStatus; forums: Forum[] }) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [opening, setOpening] = useState(false)
  const [deleting, setDeleting] = useState<Row | null>(null)

  const { data: jobData } = useQuery({
    queryKey: ['job'],
    queryFn: getCurrentJob,
    refetchInterval: (q) => (q.state.data?.job?.running ? 2000 : false),
  })
  const job = jobData?.job ?? null
  const running = job?.running ? job : null
  const { data: unfinishedData } = useQuery({
    queryKey: ['unfinished', running?.id ?? null],
    queryFn: getUnfinishedJobs,
  })
  const { data: othersData } = useQuery({ queryKey: ['other-sources'], queryFn: getOtherSources })
  const missing = (othersData?.items ?? []).filter((o) => !o.exists)

  // A finished job changes the list: refresh it once.
  const jobState = job?.state
  useEffect(() => {
    if (jobState && jobState !== 'running' && jobState !== 'stopping') {
      queryClient.invalidateQueries({ queryKey: ['forums'] })
      queryClient.invalidateQueries({ queryKey: ['unfinished'] })
    }
  }, [jobState, queryClient])

  // First run: set up the Baidu login before anything else.
  const needsSetup = !app.auth.configured && forums.length === 0
  useEffect(() => {
    if (needsSetup && sessionStorage.getItem(SKIP_SETUP_KEY) !== '1') {
      navigate({ to: '/setup', search: { first: true } })
    }
  }, [needsSetup, navigate])

  const rows = buildRows(forums, unfinishedData?.items ?? [], running)

  const update = useMutation({
    mutationFn: (row: Row) =>
      startJob(row.forum ? { archive_dir: row.folder } : { forum: row.unfinished?.forum }),
    onSuccess: (j) => {
      queryClient.setQueryData(['job'], { job: j })
      navigate({ to: '/task' })
    },
  })
  const remove = useMutation({
    mutationFn: (row: Row) => deleteArchive(row.folder),
    onSuccess: () => {
      setDeleting(null)
      queryClient.invalidateQueries({ queryKey: ['other-sources'] })
      queryClient.invalidateQueries({ queryKey: ['forums'] })
      queryClient.invalidateQueries({ queryKey: ['unfinished'] })
      queryClient.invalidateQueries({ queryKey: ['stats'] })
    },
  })

  const onUpdate = (row: Row) => {
    if (!app.auth.configured) {
      navigate({ to: '/setup', search: {} })
      return
    }
    update.mutate(row)
  }

  return (
    <div className="min-h-screen bg-[#F6F6F8]">
      <header className="sticky top-0 z-20 flex items-center gap-[12px] border-b border-[#e4e6eb] bg-white px-[24px] py-[10px]">
        <h1 className="shrink-0 text-[16px] leading-[1.4] font-bold text-[#333]">我的存档</h1>
        <SearchBox />
        <SecondaryButton onClick={() => setOpening(!opening)}>打开其他存档…</SecondaryButton>
        <Link
          to="/new"
          className="shrink-0 rounded-[4px] bg-[#4096ff] px-[16px] py-[7px] text-[13px] font-medium text-white hover:bg-[#66b1ff]"
        >
          新建
        </Link>
        <Link to="/settings" className="shrink-0 px-[4px] py-[6px] text-[13px] text-[#606266] hover:text-[#4096ff]">
          设置
        </Link>
      </header>
      {opening && <OpenOther app={app} onDone={() => setOpening(false)} />}

      <div className="mx-auto max-w-[980px] px-[20px] py-[20px]">
        {running && <TaskStrip job={running} />}
        {update.error && (
          <p className="mb-[12px] text-[13px] text-[#b42318]">
            {(update.error as Error & { code?: string }).code === 'job_running'
              ? '已经有一个任务在进行，一次只能做一个。'
              : update.error.message}
          </p>
        )}
        {!app.archives_dir_exists && (
          <p className="mb-[12px] rounded-[6px] border border-[#ffe7ba] bg-[#fffbf0] px-[14px] py-[10px] text-[13px] text-[#8a5a00]">
            找不到存档位置 {app.archives_dir}。如果移动过这个文件夹，请在
            <Link to="/settings" className="mx-[2px] text-[#4096ff] hover:underline">
              设置
            </Link>
            里选它现在的位置。
          </p>
        )}
        {rows.length === 0 && missing.length === 0 ? (
          <Empty app={app} />
        ) : (
          <div className="overflow-hidden rounded-[8px] border border-[#e4e6eb] bg-white">
            {rows.map((row, i) => (
              <ArchiveRow
                key={row.key}
                row={row}
                first={i === 0}
                home={app.archives_dir}
                busy={update.isPending || !!running}
                onUpdate={() => onUpdate(row)}
                onDelete={() => setDeleting(row)}
              />
            ))}
            {missing.map((source, i) => (
              <MissingRow key={source.path} source={source} first={rows.length === 0 && i === 0} app={app} />
            ))}
          </div>
        )}
        {rows.length > 0 && (
          <p className="mt-[10px] break-all text-[12px] text-[#9499A0]">存档位置：{app.archives_dir}</p>
        )}
      </div>

      {deleting && (
        <ConfirmDialog
          title={`删除「${deleting.name}${deleting.isUser ? '' : '吧'}」的存档？`}
          body={
            <>
              <p>整个文件夹会移到回收站，需要时可以从回收站还原。</p>
              <p className="mt-[4px] break-all text-[12px] text-[#9499A0]">{deleting.folder}</p>
              {remove.error && <p className="mt-[6px] text-[#b42318]">删除失败：{remove.error.message}</p>}
            </>
          }
          confirm="移到回收站"
          busy={remove.isPending}
          onCancel={() => {
            setDeleting(null)
            remove.reset()
          }}
          onConfirm={() => remove.mutate(deleting)}
        />
      )}
    </div>
  )
}

function buildRows(forums: Forum[], unfinished: UnfinishedJob[], running: JobProgress | null): Row[] {
  const norm = (p?: string | null) => (p || '').replace(/[\\/]+$/, '').replace(/\//g, '\\').toLowerCase()
  const rows: Row[] = forums.map((forum) => {
    const folder = forum.archive_dir || forum.forum_key
    const isUser = /^User_/.test(folder.split(/[\\/]/).pop() || '')
    const pending = unfinished.find((u) => u.archive_dir && norm(u.archive_dir) === norm(folder))
    const isRunning = !!running && norm(running.archive_dir) === norm(folder)
    return {
      key: folder,
      name: forum.forum_name,
      isUser,
      folder,
      forum,
      unfinished: pending,
      status: isRunning ? 'running' : pending ? 'unfinished' : 'complete',
    }
  })
  for (const u of unfinished) {
    if (u.archive_dir) continue // shown on its archive's row
    rows.push({ key: u.raw_dir, name: u.forum, isUser: false, folder: u.raw_dir, unfinished: u, status: 'unfinished' })
  }
  if (running && !running.archive_dir && !rows.some((r) => norm(r.folder) === norm(running.raw_dir))) {
    rows.push({ key: running.raw_dir || running.id, name: running.forum, isUser: false, folder: running.raw_dir || '', status: 'running' })
  } else if (running && !running.archive_dir) {
    for (const r of rows) if (norm(r.folder) === norm(running.raw_dir)) r.status = 'running'
  }
  return rows.sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'))
}

function ArchiveRow({
  row,
  first,
  home,
  busy,
  onUpdate,
  onDelete,
}: {
  row: Row
  first: boolean
  home: string
  busy: boolean
  onUpdate: () => void
  onDelete: () => void
}) {
  const navigate = useNavigate()
  const f = row.forum
  const u = row.unfinished
  const facts = f
    ? [
        `${f.archived_threads.toLocaleString()} 个主题`,
        f.archived_posts !== undefined ? `${f.archived_posts.toLocaleString()} 条帖子` : null,
        dateRange(f.earliest_time, f.latest_time),
        f.size_bytes ? formatSize(f.size_bytes) : null,
      ]
    : [u?.total ? `已下载 ${u.done.toLocaleString()} / ${u.total.toLocaleString()} 个主题` : '还在获取帖子列表']
  const updatedAt = f?.updated_at ?? u?.updated_at
  const parent = row.folder.split(/[\\/]/).slice(0, -1).join('\\')
  const elsewhere = f && !samePath(parent, home)
  const view = () =>
    f &&
    navigate({
      to: '/forums/$forumKey',
      params: { forumKey: encodeForumKey(f.forum_key) },
      search: { page: 1, sort: 'create_time', order: 'desc' },
    })

  return (
    <div className={`flex items-center gap-[14px] px-[18px] py-[14px] ${first ? '' : 'border-t border-[#f0f1f3]'}`}>
      <div className="flex h-[44px] w-[44px] shrink-0 items-center justify-center rounded-[6px] bg-gradient-to-br from-[#4096ff] to-[#69b4ff] text-[17px] font-bold text-white">
        {row.name[0]}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-[8px]">
          <span className="truncate text-[15px] font-bold text-[#18191C]">
            {row.name}
            {row.isUser ? '' : '吧'}
          </span>
          <StatusBadge status={row.status} />
        </div>
        <div className="mt-[3px] text-[12px] text-[#606266]">{facts.filter(Boolean).join(' · ')}</div>
        <div className="mt-[2px] truncate text-[11px] text-[#9499A0]">
          {updatedAt ? `最后更新 ${formatTime(updatedAt)}` : ''}
          {elsewhere ? ` · 位于 ${parent}` : ''}
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-[6px]">
        {row.status === 'running' ? (
          <Link
            to="/task"
            className="rounded-[4px] border border-[#4096ff] px-[14px] py-[6px] text-[13px] text-[#4096ff] hover:bg-[#f4f8ff]"
          >
            查看任务
          </Link>
        ) : (
          <>
            {f && <PrimaryButton onClick={view}>查看</PrimaryButton>}
            {!row.isUser && (
              <SecondaryButton onClick={onUpdate} disabled={busy}>
                {row.status === 'unfinished' ? '继续' : '更新'}
              </SecondaryButton>
            )}
          </>
        )}
        <SecondaryButton onClick={() => openFolder(row.folder, true)}>在文件夹中显示</SecondaryButton>
        <button
          type="button"
          disabled={row.status === 'running'}
          onClick={onDelete}
          className="shrink-0 px-[6px] py-[7px] text-[13px] text-[#9499A0] hover:text-[#f04438] disabled:opacity-40"
        >
          删除
        </button>
      </div>
    </div>
  )
}

function MissingRow({ source, first, app }: { source: OtherSource; first: boolean; app: AppStatus }) {
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [path, setPath] = useState('')
  const [error, setError] = useState('')
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['other-sources'] })
    queryClient.invalidateQueries({ queryKey: ['forums'] })
    queryClient.invalidateQueries({ queryKey: ['unfinished'] })
  }
  const relocate = useMutation({
    mutationFn: (next: string) => relocateSource(source.path, next),
    onSuccess: refresh,
    onError: (err: Error & { code?: string }) =>
      setError(err.code === 'not_an_archive' ? '这个文件夹里没有找到存档。' : err.code === 'not_found' ? '找不到这个文件夹。' : err.message),
  })
  const remove = useMutation({ mutationFn: () => removeSource(source.path), onSuccess: refresh })
  const pick = useMutation({
    mutationFn: pickFolder,
    onSuccess: (res) => {
      if (res.path) relocate.mutate(res.path)
    },
  })
  const name = source.path.split(/[\\/]/).filter(Boolean).pop() || source.path
  return (
    <div className={`px-[18px] py-[14px] ${first ? '' : 'border-t border-[#f0f1f3]'}`}>
      <div className="flex items-center gap-[14px]">
        <div className="flex h-[44px] w-[44px] shrink-0 items-center justify-center rounded-[6px] bg-[#eef0f3] text-[17px] font-bold text-[#9499A0]">
          ?
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-[8px]">
            <span className="truncate text-[15px] font-bold text-[#606266]">{name}</span>
            <span className="shrink-0 rounded-[3px] bg-[#fff5f5] px-[6px] py-[1px] text-[11px] text-[#b42318]">找不到这个存档</span>
          </div>
          <div className="mt-[3px] truncate text-[12px] text-[#9499A0]">原来在 {source.path}</div>
        </div>
        <div className="flex shrink-0 items-center gap-[6px]">
          <SecondaryButton onClick={() => (app.can_pick_folder ? pick.mutate() : setEditing(!editing))}>
            重新指定位置
          </SecondaryButton>
          <button
            type="button"
            onClick={() => remove.mutate()}
            className="shrink-0 px-[6px] py-[7px] text-[13px] text-[#9499A0] hover:text-[#f04438]"
          >
            从列表移除
          </button>
        </div>
      </div>
      {editing && (
        <form
          className="mt-[10px] flex gap-[8px] pl-[58px]"
          onSubmit={(e) => {
            e.preventDefault()
            if (path.trim()) relocate.mutate(path.trim())
          }}
        >
          <input
            type="text"
            value={path}
            onChange={(e) => {
              setPath(e.target.value)
              setError('')
            }}
            placeholder="粘贴它现在所在的文件夹路径"
            className="min-w-0 flex-1 rounded-[4px] border border-[#dcdfe6] bg-[#f8f9fa] px-[12px] py-[7px] text-[13px] placeholder:text-[#c0c4cc] focus:border-[#4096ff] focus:outline-none"
          />
          <SecondaryButton type="submit" disabled={!path.trim() || relocate.isPending}>
            确定
          </SecondaryButton>
        </form>
      )}
      {error && <p className="mt-[6px] pl-[58px] text-[13px] text-[#b42318]">{error}</p>}
    </div>
  )
}

function StatusBadge({ status }: { status: Status }) {
  const styles: Record<Status, [string, string]> = {
    complete: ['完整', 'bg-[#f3fbf5] text-[#1f6f3a]'],
    unfinished: ['未完成，可继续', 'bg-[#fffbf0] text-[#8a5a00]'],
    running: ['正在下载', 'bg-[#f4f8ff] text-[#2f6bd8]'],
  }
  const [label, cls] = styles[status]
  return <span className={`shrink-0 rounded-[3px] px-[6px] py-[1px] text-[11px] ${cls}`}>{label}</span>
}

function TaskStrip({ job }: { job: JobProgress }) {
  const d = job.download
  const stage =
    job.stage === 'merge'
      ? '整理'
      : job.stage === 'par2'
        ? '校验'
        : job.stage === 'download' && d.total !== null
          ? `抓取 ${d.done.toLocaleString()} / ${d.total.toLocaleString()}`
          : '抓取'
  return (
    <Link
      to="/task"
      className="mb-[14px] flex items-center gap-[10px] rounded-[6px] border border-[#d9e8ff] bg-[#f4f8ff] px-[14px] py-[8px] text-[13px] text-[#3a5a8c] hover:border-[#4096ff]"
    >
      <span className="font-medium">正在{job.mode === 'update' ? '更新' : '归档'} {job.forum}吧</span>
      <span className="text-[#6b84aa]">{stage}</span>
      <span className="ml-auto text-[#4096ff]">任务</span>
    </Link>
  )
}

function SearchBox() {
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  return (
    <form
      className="flex-1"
      onSubmit={(e) => {
        e.preventDefault()
        if (q.trim()) navigate({ to: '/search', search: { q: q.trim() } })
      }}
    >
      <input
        type="text"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="搜索所有存档里的帖子……"
        className="w-full max-w-[320px] rounded-[4px] border border-[#dcdfe6] bg-[#f8f9fa] px-[12px] py-[6px] text-[13px] placeholder:text-[#c0c4cc] focus:border-[#4096ff] focus:outline-none"
      />
    </form>
  )
}

function OpenOther({ app, onDone }: { app: AppStatus; onDone: () => void }) {
  const queryClient = useQueryClient()
  const [path, setPath] = useState('')
  const [error, setError] = useState('')
  const add = useMutation({
    mutationFn: addSource,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['forums'] })
      queryClient.invalidateQueries({ queryKey: ['sources'] })
      queryClient.invalidateQueries({ queryKey: ['unfinished'] })
      queryClient.invalidateQueries({ queryKey: ['other-sources'] })
      onDone()
    },
    onError: (err: Error) =>
      setError(
        err.message.includes('master.db')
          ? '这个文件夹里没有找到存档。请选择存档文件夹（里面有 master.db），或者放着多个存档的上一级文件夹。'
          : err.message.includes('does not exist')
            ? '找不到这个文件夹。'
            : err.message,
      ),
  })
  const pick = useMutation({
    mutationFn: pickFolder,
    onSuccess: (res) => {
      if (res.path) add.mutate(res.path)
    },
  })

  return (
    <div className="border-b border-[#e4e6eb] bg-white px-[24px] py-[14px]">
      <div className="mx-auto max-w-[940px]">
        <p className="text-[13px] text-[#606266]">
          选择一个存档文件夹（例如别人拷给你的 Ba_某某_260101），或者放着多个存档的文件夹。打开后会一直显示在「我的存档」里。
        </p>
        <div className="mt-[10px] flex gap-[8px]">
          {app.can_pick_folder && (
            <PrimaryButton onClick={() => pick.mutate()} disabled={pick.isPending || add.isPending}>
              选择文件夹
            </PrimaryButton>
          )}
          <form
            className="flex flex-1 gap-[8px]"
            onSubmit={(e) => {
              e.preventDefault()
              if (path.trim()) add.mutate(path.trim())
            }}
          >
            <input
              type="text"
              value={path}
              onChange={(e) => {
                setPath(e.target.value)
                setError('')
              }}
              placeholder="或者粘贴文件夹路径"
              className="min-w-0 flex-1 rounded-[4px] border border-[#dcdfe6] bg-[#f8f9fa] px-[12px] py-[7px] text-[13px] placeholder:text-[#c0c4cc] focus:border-[#4096ff] focus:outline-none"
            />
            <SecondaryButton type="submit" disabled={!path.trim() || add.isPending}>
              打开
            </SecondaryButton>
          </form>
        </div>
        {error && <p className="mt-[8px] text-[13px] text-[#b42318]">{error}</p>}
      </div>
    </div>
  )
}

function Empty({ app }: { app: AppStatus }) {
  const navigate = useNavigate()
  return (
    <div className="flex flex-col items-center rounded-[8px] border border-[#e4e6eb] bg-white px-[24px] py-[56px] text-center">
      <h2 className="text-[20px] leading-[1.4] font-bold text-[#18191C]">还没有存档</h2>
      <p className="mt-[8px] max-w-[440px] text-[13px] leading-[21px] text-[#606266]">
        输入一个贴吧的名字，程序会把它的帖子、图片和视频下载到这台电脑上，之后不联网也能看。
      </p>
      <button
        type="button"
        onClick={() => navigate({ to: '/new' })}
        className="mt-[20px] rounded-[4px] bg-[#4096ff] px-[22px] py-[9px] text-[14px] font-medium text-white hover:bg-[#66b1ff]"
      >
        新建
      </button>
      <p className="mt-[18px] break-all text-[12px] text-[#9499A0]">存档位置：{app.archives_dir}</p>
    </div>
  )
}

function samePath(a: string, b: string): boolean {
  const norm = (p: string) => p.replace(/[\\/]+$/, '').replace(/\//g, '\\').toLowerCase()
  return norm(a) === norm(b)
}

function dateRange(start?: number | null, end?: number | null): string | null {
  if (!start || !end) return null
  const fmt = (t: number) => {
    const d = new Date(t * 1000)
    return `${d.getFullYear()}.${String(d.getMonth() + 1).padStart(2, '0')}`
  }
  const a = fmt(start)
  const b = fmt(end)
  return a === b ? a : `${a} – ${b}`
}

function formatTime(t: number): string {
  const d = new Date(t * 1000)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function formatSize(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`
  if (bytes >= 1024 ** 2) return `${Math.round(bytes / 1024 ** 2)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}
