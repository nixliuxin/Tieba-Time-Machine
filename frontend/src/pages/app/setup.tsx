import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { useEffect, useState } from 'react'
import { AppPage, Card, Notice, PrimaryButton, SecondaryButton, useAppStatus } from '@/components/tieba/app-shell'
import { Spinner } from '@/components/ui/spinner'
import {
  type LoginCheckStatus,
  cancelBaiduLogin,
  getBaiduLogin,
  loginCheckMessage,
  saveBduss,
  startBaiduLogin,
} from '@/lib/app-api'

export const SKIP_SETUP_KEY = 'tieba-skip-setup'

export default function SetupPage() {
  const { first, next } = useSearch({ strict: false }) as { first?: boolean; next?: 'new' }
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { data: status } = useAppStatus()
  const [value, setValue] = useState('')
  const [result, setResult] = useState<{ status: LoginCheckStatus; detail?: string } | null>(null)
  const [savedUser, setSavedUser] = useState<string | null>(null)
  const [baiduActive, setBaiduActive] = useState(false)

  const done = (user: string) => {
    setSavedUser(user)
    queryClient.invalidateQueries({ queryKey: ['app-status'] })
  }

  const save = useMutation({
    mutationFn: ({ skip }: { skip: boolean }) => saveBduss(value, skip),
    onSuccess: (res) => {
      setResult({ status: res.status, detail: res.detail })
      if (res.status === 'ok' || res.status === 'saved_unverified') {
        setValue('')
        done(res.auth.user)
      }
    },
    onError: (err: Error & { code?: string }) => {
      setResult({ status: err.code === 'bduss_format' ? 'invalid' : 'error', detail: err.message })
    },
  })

  const baidu = useQuery({
    queryKey: ['baidu-login'],
    queryFn: getBaiduLogin,
    enabled: baiduActive,
    refetchInterval: baiduActive ? 1000 : false,
  })
  const baiduState = baiduActive ? baidu.data?.state : undefined
  const lastBaidu = baidu.data
  useEffect(() => {
    if (baiduActive && lastBaidu && ['ok', 'failed', 'closed'].includes(lastBaidu.state)) {
      setBaiduActive(false)
      if (lastBaidu.state === 'ok') {
        done(lastBaidu.user)
      }
    }
  }, [baiduActive, lastBaidu]) // eslint-disable-line react-hooks/exhaustive-deps

  const openBaidu = useMutation({
    mutationFn: startBaiduLogin,
    onSuccess: () => {
      setResult(null)
      setBaiduActive(true)
    },
  })

  const formatHint = value.trim() && value.trim().length < 40 ? '这段看起来太短了。BDUSS 通常是一长串字母和数字。' : ''

  return (
    <AppPage title={first ? '欢迎使用贴吧时光机' : '设置百度登录'} back={!first}>
      <Card>
        <h2 className="leading-[1.4] text-[18px] font-bold text-[#18191C]">设置百度登录</h2>
        <p className="mt-[6px] text-[13px] leading-[21px] text-[#606266]">
          归档贴吧要用你自己的百度账号登录状态去访问。登录状态只保存在这台电脑上，不会上传到任何地方。
        </p>

        {savedUser !== null ? (
          <div className="mt-[20px] space-y-[16px]">
            <Notice tone="ok">已保存登录{savedUser ? `：${savedUser}` : ''}。</Notice>
            <div className="flex gap-[8px]">
              <PrimaryButton onClick={() => navigate({ to: '/new' })}>{next === 'new' ? '继续新建' : '新建'}</PrimaryButton>
              <SecondaryButton onClick={() => navigate({ to: '/' })}>返回我的存档</SecondaryButton>
            </div>
          </div>
        ) : (
          <>
            {status?.baidu_login_available && (
              <div className="mt-[20px]">
                <PrimaryButton
                  onClick={() => openBaidu.mutate()}
                  disabled={baiduActive || openBaidu.isPending}
                >
                  用百度账号登录
                </PrimaryButton>
                <div className="mt-[10px] min-h-[20px] text-[13px] text-[#606266]">
                  {baiduState === 'waiting' && (
                    <span className="inline-flex items-center gap-[6px]">
                      <Spinner className="size-[14px]" />
                      请在弹出的百度窗口里登录，登录好后会自动回来。
                      <button
                        type="button"
                        className="text-[#4096ff] hover:underline"
                        onClick={() => {
                          cancelBaiduLogin()
                          setBaiduActive(false)
                        }}
                      >
                        取消
                      </button>
                    </span>
                  )}
                  {baiduState === 'checking' && (
                    <span className="inline-flex items-center gap-[6px]">
                      <Spinner className="size-[14px]" />
                      正在检查登录……
                    </span>
                  )}
                  {!baiduActive && lastBaidu?.state === 'failed' && (
                    <span className="text-[#b42318]">
                      {loginCheckMessage(lastBaidu.error?.code || 'error', lastBaidu.error?.detail)}
                    </span>
                  )}
                  {!baiduActive && lastBaidu?.state === 'closed' && <span>登录窗口已关闭，没有完成登录。</span>}
                </div>
              </div>
            )}

            <div className={status?.baidu_login_available ? 'mt-[16px] border-t border-[#eef0f3] pt-[18px]' : 'mt-[20px]'}>
              <h3 className="leading-[1.4] text-[14px] font-bold text-[#333]">
                {status?.baidu_login_available ? '或者手动粘贴 BDUSS' : '粘贴 BDUSS'}
              </h3>
              <ol className="mt-[8px] list-decimal space-y-[3px] pl-[20px] text-[13px] leading-[21px] text-[#606266]">
                <li>用电脑上的浏览器打开 tieba.baidu.com，登录你的百度账号。</li>
                <li>按 F12 打开开发者工具。</li>
                <li>
                  点「应用」（Application），在左边找到「Cookie」→ https://tieba.baidu.com。
                </li>
                <li>在列表里找到名为 BDUSS 的一行，复制它的「值」，粘贴到下面。</li>
              </ol>
              <form
                className="mt-[12px]"
                onSubmit={(e) => {
                  e.preventDefault()
                  if (value.trim()) save.mutate({ skip: false })
                }}
              >
                <textarea
                  value={value}
                  onChange={(e) => {
                    setValue(e.target.value)
                    setResult(null)
                  }}
                  rows={3}
                  spellCheck={false}
                  autoComplete="off"
                  placeholder="在这里粘贴 BDUSS 的值"
                  className="w-full resize-none rounded-[4px] border border-[#dcdfe6] bg-[#f8f9fa] px-[12px] py-[8px] font-mono text-[12px] text-[#333] placeholder:font-sans placeholder:text-[#c0c4cc] focus:border-[#4096ff] focus:outline-none"
                />
                {formatHint && <p className="mt-[4px] text-[12px] text-[#9499A0]">{formatHint}</p>}
                <div className="mt-[10px] flex items-center gap-[10px]">
                  <PrimaryButton type="submit" disabled={!value.trim() || save.isPending}>
                    {save.isPending ? '正在检查……' : '检查并保存'}
                  </PrimaryButton>
                  {save.isPending && <Spinner className="size-[16px] text-[#9499A0]" />}
                </div>
              </form>
              {result && result.status !== 'ok' && result.status !== 'saved_unverified' && (
                <div className="mt-[12px] space-y-[8px]">
                  <Notice tone="error">{loginCheckMessage(result.status, result.detail)}</Notice>
                  {(result.status === 'network' || result.status === 'error') && (
                    <button
                      type="button"
                      className="text-[12px] text-[#9499A0] hover:text-[#4096ff]"
                      onClick={() => save.mutate({ skip: true })}
                    >
                      不检查，直接保存
                    </button>
                  )}
                </div>
              )}
            </div>
          </>
        )}
      </Card>

      {first && savedUser === null && (
        <p className="mt-[16px] text-center text-[13px] text-[#9499A0]">
          只想查看已有的存档？
          <Link
            to="/"
            onClick={() => sessionStorage.setItem(SKIP_SETUP_KEY, '1')}
            className="ml-[4px] text-[#4096ff] hover:underline"
          >
            先跳过
          </Link>
        </p>
      )}
    </AppPage>
  )
}
