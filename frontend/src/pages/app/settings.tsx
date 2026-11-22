import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { AppPage, Card, Notice, PrimaryButton, SecondaryButton, useAppStatus } from '@/components/tieba/app-shell'
import { AppApiError, clearBduss, openFolder, pickFolder, quitApp, updateSettings } from '@/lib/app-api'

export default function SettingsPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { data: status } = useAppStatus()
  const [editing, setEditing] = useState<string | null>(null)
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null)

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['app-status'] })
    queryClient.invalidateQueries({ queryKey: ['forums'] })
    queryClient.invalidateQueries({ queryKey: ['stats'] })
    queryClient.invalidateQueries({ queryKey: ['sources'] })
  }

  const logout = useMutation({ mutationFn: clearBduss, onSuccess: refresh })
  const save = useMutation({
    mutationFn: updateSettings,
    onSuccess: () => {
      setEditing(null)
      setMessage({ tone: 'ok', text: '已更改，「我的存档」会列出这个文件夹里的存档。' })
      refresh()
    },
    onError: (err: Error) => {
      const code = err instanceof AppApiError ? err.code : ''
      const text =
        code === 'path_not_absolute'
          ? '请填写完整的文件夹路径，例如 D:\\贴吧归档。'
          : code === 'path_not_writable'
            ? '这个文件夹没法写入，请换一个。'
            : code === 'job_running'
              ? '有任务在进行时不能更改位置。'
              : err.message
      setMessage({ tone: 'error', text })
    },
  })
  const pick = useMutation({
    mutationFn: pickFolder,
    onSuccess: (res) => {
      if (res.path) save.mutate(res.path)
    },
  })

  if (!status) {
    return <AppPage title="设置">{null}</AppPage>
  }
  const auth = status.auth

  return (
    <AppPage title="设置">
      <div className="space-y-[16px]">
        <Card>
          <h2 className="leading-[1.4] text-[15px] font-bold text-[#18191C]">百度登录</h2>
          {auth.configured ? (
            <p className="mt-[8px] text-[13px] text-[#606266]">
              {auth.verified ? '已设置，有效' : '已设置，保存时没有检查'}
              {auth.user ? `（账号：${auth.user}）` : ''}
              {auth.saved_at && <span className="ml-[8px] text-[#9499A0]">保存于 {auth.saved_at}</span>}
            </p>
          ) : (
            <p className="mt-[8px] text-[13px] text-[#606266]">未设置。新建或更新存档前需要先登录。</p>
          )}
          <p className="mt-[4px] text-[12px] text-[#9499A0]">这是你自己的登录状态，只保存在这台电脑上。</p>
          <div className="mt-[14px] flex gap-[8px]">
            <PrimaryButton onClick={() => navigate({ to: '/setup' })}>{auth.configured ? '重新登录' : '设置登录'}</PrimaryButton>
            {auth.configured && (
              <SecondaryButton onClick={() => logout.mutate()} disabled={logout.isPending}>
                清除
              </SecondaryButton>
            )}
          </div>
        </Card>

        <Card>
          <h2 className="leading-[1.4] text-[15px] font-bold text-[#18191C]">存档位置</h2>
          <p className="mt-[8px] break-all text-[13px] text-[#333]">{status.archives_dir}</p>
          <p className="mt-[4px] text-[12px] text-[#9499A0]">
            整个文件夹可以移动、改名或拷到别的电脑。移动以后在这里选新的位置，存档和没下载完的任务都会重新出现。更改位置不会移动任何文件。
          </p>
          {editing !== null ? (
            <form
              className="mt-[12px] flex gap-[8px]"
              onSubmit={(e) => {
                e.preventDefault()
                if (editing.trim()) save.mutate(editing.trim())
              }}
            >
              <input
                type="text"
                value={editing}
                onChange={(e) => setEditing(e.target.value)}
                className="min-w-0 flex-1 rounded-[4px] border border-[#dcdfe6] bg-[#f8f9fa] px-[12px] py-[7px] text-[13px] focus:border-[#4096ff] focus:outline-none"
              />
              <PrimaryButton type="submit" disabled={save.isPending}>
                保存
              </PrimaryButton>
              <SecondaryButton onClick={() => setEditing(null)}>取消</SecondaryButton>
            </form>
          ) : (
            <div className="mt-[12px] flex flex-wrap gap-[8px]">
              {status.can_pick_folder ? (
                <PrimaryButton onClick={() => pick.mutate()} disabled={pick.isPending || save.isPending}>
                  选择文件夹
                </PrimaryButton>
              ) : null}
              <SecondaryButton onClick={() => setEditing(status.archives_dir)}>手动填写路径</SecondaryButton>
              <SecondaryButton onClick={() => openFolder()}>打开文件夹</SecondaryButton>
              {status.archives_dir !== status.default_archives_dir && (
                <SecondaryButton onClick={() => save.mutate(status.default_archives_dir)}>恢复默认</SecondaryButton>
              )}
            </div>
          )}
          {message && (
            <div className="mt-[12px]">
              <Notice tone={message.tone}>{message.text}</Notice>
            </div>
          )}
        </Card>

        <Card>
          <h2 className="leading-[1.4] text-[15px] font-bold text-[#18191C]">关于</h2>
          <div className="mt-[8px] space-y-[4px] text-[13px] text-[#606266]">
            <p>贴吧时光机 {status.version}</p>
            <p>
              PAR2 校验文件：
              {status.par2_available ? '已找到 par2，任务完成后会自动生成。' : '没有找到 par2，会跳过这一步，不影响存档和查看。'}
            </p>
          </div>
          {status.can_quit && (
            <div className="mt-[14px]">
              <SecondaryButton onClick={() => quitApp()}>退出程序</SecondaryButton>
            </div>
          )}
        </Card>
      </div>
    </AppPage>
  )
}
