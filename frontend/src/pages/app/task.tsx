// 新建 (start an archive job) and 任务 (the running / finished job).
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from '@tanstack/react-router'
import { useEffect, useState } from 'react'
import {
  AppPage,
  Card,
  Notice,
  PrimaryButton,
  ProgressBar,
  SecondaryButton,
  useAppStatus,
} from '@/components/tieba/app-shell'
import { Spinner } from '@/components/ui/spinner'
import { encodeForumKey } from '@/lib/api'
import { type JobProgress, AppApiError, formatDuration, getCurrentJob, jobErrorMessage, startJob, stopJob } from '@/lib/app-api'

// ── 新建 ──────────────────────────────────────────────────────

export function NewPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { data: status } = useAppStatus()
  const [forum, setForum] = useState('')

  // No login yet: set it up first, then come back here.
  useEffect(() => {
    if (status && !status.auth.configured) {
      navigate({ to: '/setup', search: { next: 'new' } })
    }
  }, [status, navigate])

  const start = useMutation({
    mutationFn: (name: string) => startJob({ forum: name }),
    onSuccess: (job) => {
      queryClient.setQueryData(['job'], { job })
      navigate({ to: '/task' })
    },
  })
  const name = forum.trim()
  const error = start.error
  const errorText =
    error instanceof AppApiError
      ? error.code === 'job_running'
        ? '已经有一个任务在进行，请等它结束或者先停止它。'
        : error.code === 'bad_forum_name'
          ? '吧名里有不能用的字符。'
          : error.code === 'bduss_missing'
            ? '还没有设置百度登录。'
            : error.message
      : error?.message

  return (
    <AppPage title="新建">
      <Card>
        <h2 className="text-[18px] leading-[1.4] font-bold text-[#18191C]">归档一个贴吧</h2>
        <p className="mt-[6px] text-[13px] leading-[21px] text-[#606266]">
          会下载这个吧的全部帖子、图片和视频，存在这台电脑上。大吧可能要几个小时甚至几天，可以随时停止，之后在「我的存档」里点「继续」接着下载。
        </p>
        <form
          className="mt-[18px]"
          onSubmit={(e) => {
            e.preventDefault()
            if (name) start.mutate(name)
          }}
        >
          <label htmlFor="forum-name" className="text-[13px] font-medium text-[#333]">
            吧名
          </label>
          <div className="mt-[6px] flex gap-[8px]">
            <div className="flex flex-1 items-center rounded-[4px] border border-[#dcdfe6] bg-[#f8f9fa] focus-within:border-[#4096ff]">
              <input
                id="forum-name"
                type="text"
                value={forum}
                onChange={(e) => setForum(e.target.value)}
                placeholder="例如：魔兽世界"
                autoComplete="off"
                className="min-w-0 flex-1 bg-transparent px-[12px] py-[9px] text-[14px] text-[#333] placeholder:text-[#c0c4cc] focus:outline-none"
              />
              <span className="pr-[12px] text-[14px] text-[#9499A0]">吧</span>
            </div>
            <PrimaryButton type="submit" disabled={!name || start.isPending || !status?.auth.configured}>
              {start.isPending ? '正在开始……' : '开始归档'}
            </PrimaryButton>
          </div>
          {name.endsWith('吧') && name.length > 1 && (
            <p className="mt-[6px] text-[12px] text-[#9499A0]">只写名字就行，不用加「吧」字。</p>
          )}
          {errorText && <p className="mt-[8px] text-[13px] text-[#b42318]">{errorText}</p>}
        </form>
        {status && (
          <p className="mt-[16px] break-all text-[12px] text-[#9499A0]">
            存档会放在 {status.archives_dir}（可以在
            <Link to="/settings" className="mx-[2px] text-[#4096ff] hover:underline">
              设置
            </Link>
            里更改）
          </p>
        )}
      </Card>
    </AppPage>
  )
}

// ── 任务 ──────────────────────────────────────────────────────

const STEPS: Array<{ key: 'scrape' | 'merge' | 'par2'; label: string }> = [
  { key: 'scrape', label: '抓取' },
  { key: 'merge', label: '整理' },
  { key: 'par2', label: '校验' },
]

function stepOf(stage: JobProgress['stage']): number {
  if (stage === 'merge') return 1
  if (stage === 'par2') return 2
  if (stage === 'finish') return 3
  return 0
}

export function TaskPage() {
  const { data, isLoading } = useQuery({
    queryKey: ['job'],
    queryFn: getCurrentJob,
    refetchInterval: (q) => (q.state.data?.job?.running ? 1000 : false),
  })
  const job = data?.job ?? null
  return (
    <AppPage title="任务">
      {job ? (
        <JobView job={job} />
      ) : (
        !isLoading && (
          <Card>
            <p className="text-[14px] text-[#606266]">现在没有任务。</p>
            <div className="mt-[14px] flex gap-[8px]">
              <Link
                to="/new"
                className="rounded-[4px] bg-[#4096ff] px-[18px] py-[8px] text-[14px] font-medium text-white hover:bg-[#66b1ff]"
              >
                新建
              </Link>
            </div>
          </Card>
        )
      )}
    </AppPage>
  )
}

function JobView({ job }: { job: JobProgress }) {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const [showLog, setShowLog] = useState(false)
  const stop = useMutation({
    mutationFn: stopJob,
    onSuccess: (res) => queryClient.setQueryData(['job'], res),
  })
  const restart = useMutation({
    mutationFn: () => startJob(job.archive_dir ? { archive_dir: job.archive_dir } : { forum: job.forum }),
    onSuccess: (j) => {
      queryClient.setQueryData(['job'], { job: j })
      queryClient.invalidateQueries({ queryKey: ['job'] })
    },
  })
  const back = () => navigate({ to: '/' })

  const stepIndex = stepOf(job.stage)
  const verb = job.mode === 'update' ? '更新' : '归档'
  const title =
    job.state === 'done'
      ? `${job.forum}吧 已完成`
      : job.state === 'stopped'
        ? `${job.forum}吧 已停止`
        : job.state === 'failed'
          ? `${job.forum}吧 没有完成`
          : `正在${verb} ${job.forum}吧`
  const error = job.state === 'failed' && job.error ? jobErrorMessage(job.error.code, job.forum) : null

  return (
    <div className="space-y-[16px]">
      <Card>
        <div className="flex items-start gap-[12px]">
          <div className="min-w-0 flex-1">
            <h2 className="text-[18px] leading-[1.4] font-bold text-[#18191C]">{title}</h2>
            <p className="mt-[4px] text-[12px] text-[#9499A0]">
              {job.running ? '已用时' : '用时'} {formatDuration(job.elapsed)}
            </p>
          </div>
          {job.running && (
            <SecondaryButton onClick={() => stop.mutate()} disabled={job.state === 'stopping' || stop.isPending}>
              {job.state === 'stopping' ? '正在停止……' : '停止'}
            </SecondaryButton>
          )}
        </div>

        <ol className="mt-[20px] space-y-[14px]">
          {STEPS.map((step, i) => {
            const isCurrent = i === stepIndex && job.state !== 'done'
            const isDone = i < stepIndex || job.state === 'done'
            const skipped = step.key === 'par2' && job.result?.par2 === 'skipped'
            return (
              <li key={step.key} className="flex gap-[12px]">
                <StepDot
                  done={isDone && !skipped}
                  current={isCurrent}
                  running={job.running}
                  failed={isCurrent && job.state === 'failed'}
                />
                <div className="min-w-0 flex-1">
                  <div
                    className={`text-[14px] ${isCurrent ? 'font-medium text-[#18191C]' : isDone ? 'text-[#606266]' : 'text-[#b0b4bb]'}`}
                  >
                    {step.label}
                    {skipped && <span className="ml-[8px] text-[12px] text-[#9499A0]">未安装 par2，已跳过</span>}
                    {step.key === 'par2' && job.result?.par2 === 'failed' && (
                      <span className="ml-[8px] text-[12px] text-[#9499A0]">没有生成成功，不影响查看</span>
                    )}
                  </div>
                  {isCurrent && (job.running || job.state === 'stopped') && <StageDetail job={job} />}
                </div>
              </li>
            )
          })}
        </ol>

        {job.running && job.notice?.code === 'rate_limited' && (
          <div className="mt-[18px]">
            <Notice tone="warn">百度限制了访问速度，程序会自动放慢、等一会儿再继续。</Notice>
          </div>
        )}
      </Card>

      {job.state === 'stopped' && (
        <Card>
          <p className="text-[14px] text-[#333]">已停止。已经下载的内容都保留着，点「继续」会从停下的地方接着下载。</p>
          <div className="mt-[14px] flex gap-[8px]">
            <PrimaryButton onClick={() => restart.mutate()} disabled={restart.isPending}>
              继续
            </PrimaryButton>
            <SecondaryButton onClick={back}>返回我的存档</SecondaryButton>
          </div>
        </Card>
      )}

      {error && job.error && (
        <Card>
          <h3 className="text-[15px] leading-[1.4] font-bold text-[#b42318]">{error.title}</h3>
          <p className="mt-[6px] text-[13px] leading-[21px] text-[#606266]">{error.body}</p>
          <div className="mt-[14px] flex gap-[8px]">
            {job.error.code === 'bduss_invalid' || job.error.code === 'bduss_missing' ? (
              <PrimaryButton onClick={() => navigate({ to: '/setup', search: {} })}>重新登录</PrimaryButton>
            ) : job.error.code === 'forum_not_found' ? (
              <PrimaryButton onClick={() => navigate({ to: '/new' })}>换个吧名</PrimaryButton>
            ) : (
              <PrimaryButton onClick={() => restart.mutate()} disabled={restart.isPending}>
                重试
              </PrimaryButton>
            )}
            <SecondaryButton onClick={back}>返回我的存档</SecondaryButton>
          </div>
        </Card>
      )}

      {job.state === 'done' && job.result && (
        <Card>
          <p className="text-[14px] text-[#333]">
            共 {job.result.threads.toLocaleString()} 个主题
            {job.result.deleted > 0 && `，其中 ${job.result.deleted.toLocaleString()} 个已被删除`}
            {job.result.failed > 0 && `，${job.result.failed.toLocaleString()} 个没能下载`}。
          </p>
          {job.mode === 'update' && (
            <p className="mt-[6px] text-[13px] text-[#606266]">
              这次新增 {(job.result.added_threads ?? 0).toLocaleString()} 个主题、{(job.result.added_posts ?? 0).toLocaleString()} 条帖子
              {(job.result.refreshed_threads ?? 0) > 0 && `，其中 ${job.result.refreshed_threads} 个旧主题有新回复`}。
            </p>
          )}
          {job.result.raw_kept && (
            <p className="mt-[6px] text-[13px] text-[#8a5a00]">
              有一部分下载的内容还没整理进存档，原始文件先留着，在「我的存档」里点「继续」会补上。
            </p>
          )}
          <p className="mt-[6px] break-all text-[12px] text-[#9499A0]">{job.result.archive_dir}</p>
          <div className="mt-[14px] flex flex-wrap gap-[8px]">
            <PrimaryButton
              onClick={() =>
                navigate({
                  to: '/forums/$forumKey',
                  params: { forumKey: encodeForumKey(job.result?.archive_key || '') },
                  search: { page: 1, sort: 'create_time', order: 'desc' },
                })
              }
            >
              查看
            </PrimaryButton>
            <SecondaryButton onClick={back}>返回我的存档</SecondaryButton>
          </div>
        </Card>
      )}

      {job.log_tail.length > 0 && (
        <div>
          <button
            type="button"
            className="text-[12px] text-[#9499A0] hover:text-[#4096ff]"
            onClick={() => setShowLog(!showLog)}
          >
            {showLog ? '收起运行日志' : '显示运行日志'}
          </button>
          {showLog && (
            <pre className="mt-[8px] max-h-[260px] overflow-auto rounded-[6px] bg-[#1f2329] p-[12px] font-mono text-[11px] leading-[17px] text-[#c9d1d9]">
              {job.log_tail.slice(-40).join('\n')}
            </pre>
          )}
          {showLog && job.log_file && <p className="mt-[4px] break-all text-[11px] text-[#9499A0]">完整日志：{job.log_file}</p>}
        </div>
      )}
    </div>
  )
}

function StepDot({ done, current, running, failed }: { done: boolean; current: boolean; running: boolean; failed: boolean }) {
  if (current && running) {
    return (
      <span className="mt-[2px] flex size-[18px] shrink-0 items-center justify-center">
        <Spinner className="size-[16px] text-[#4096ff]" />
      </span>
    )
  }
  const cls = failed
    ? 'border-[#f04438] bg-[#f04438]'
    : done
      ? 'border-[#4096ff] bg-[#4096ff]'
      : current
        ? 'border-[#4096ff] bg-white'
        : 'border-[#d9dce1] bg-white'
  return <span className={`mt-[4px] size-[12px] shrink-0 rounded-full border-[2px] ${cls}`} />
}

function StageDetail({ job }: { job: JobProgress }) {
  const line = 'mt-[6px] text-[12px] text-[#606266]'
  if (job.stage === 'login') {
    return <p className={line}>正在确认百度登录是否有效……</p>
  }
  if (job.stage === 'collect') {
    const c = job.collect
    return (
      <div className="mt-[8px] space-y-[6px]">
        <ProgressBar value={c.pages_done} max={c.pages_total} />
        <p className={line}>
          {c.pages_total
            ? `获取帖子列表：已看 ${c.pages_done.toLocaleString()} / ${c.pages_total.toLocaleString()} 页，找到 ${c.threads_found.toLocaleString()} 个主题`
            : '获取帖子列表：正在确定一共有多少页……'}
        </p>
      </div>
    )
  }
  if (job.stage === 'download') {
    const d = job.download
    const showEta = d.eta_hours !== null && d.eta_hours >= 0.1 && d.speed_per_hour && d.ok >= 20 && job.running
    return (
      <div className="mt-[8px] space-y-[6px]">
        <ProgressBar value={d.done} max={d.total} />
        <p className={line}>
          {d.total !== null ? `下载帖子：${d.done.toLocaleString()} / ${d.total.toLocaleString()} 个主题` : '下载帖子：准备中……'}
          {d.failed > 0 && `，${d.failed} 个暂时失败`}
          {d.retry_pass > 0 && '（正在重试失败的主题）'}
          {showEta && `，按现在的速度大约还要 ${formatDuration((d.eta_hours ?? 0) * 3600)}`}
        </p>
        {job.current_thread && job.running && (
          <p className="truncate text-[12px] text-[#9499A0]">刚下载完：{job.current_thread}</p>
        )}
      </div>
    )
  }
  if (job.stage === 'merge') {
    const m = job.merge
    if (m.phase === 'index') {
      return (
        <div className="mt-[8px] space-y-[6px]">
          <ProgressBar value={m.index_done} max={m.index_total} />
          <p className={line}>正在建立全文搜索索引……</p>
        </div>
      )
    }
    return (
      <div className="mt-[8px] space-y-[6px]">
        {/* merge reports every 500 threads; until the first report the bar is indeterminate */}
        <ProgressBar value={m.done} max={m.done > 0 ? m.total : null} />
        <p className={line}>
          {m.total !== null ? `正在把帖子和图片整理进存档（共 ${m.total.toLocaleString()} 个主题）` : '正在整理……'}
        </p>
      </div>
    )
  }
  if (job.stage === 'par2') {
    return <p className={line}>正在生成校验文件，以后文件损坏时可以用来修复……</p>
  }
  return null
}
