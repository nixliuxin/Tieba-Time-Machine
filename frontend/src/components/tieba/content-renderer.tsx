import { useState } from 'react'
import { getMediaUrl } from '@/lib/api'

/**
 * Content fragment types as written by the scraper
 * (scraper/src/pojo/content_frag.py, ContentFragType: IntEnum starting at 1).
 * `post.contents` is a JSON array of these dataclasses serialized by orjson.
 */
const FragType = {
  TEXT: 1,
  EMOJI: 2,
  IMAGE: 3,
  AT: 4,
  LINK: 5,
  TIEBAPLUS: 6,
  VIDEO: 7,
  VOICE: 8,
  SCRAPE_ERROR: -1,
} as const

interface ContentFrag {
  type: number
  // TEXT / AT / LINK / TIEBAPLUS
  text?: string
  // EMOJI
  id?: string
  desc?: string
  // IMAGE / VIDEO / VOICE
  filename?: string
  tb_origin_src?: string
  show_width?: number
  show_height?: number
  // AT
  user_id?: number
  // LINK
  title?: string
  raw_url?: string
  // TIEBAPLUS
  url?: string
  // VIDEO
  cover_filename?: string
  tb_origin_cover_src?: string
  width?: number
  height?: number
  // VIDEO / VOICE
  duration?: number
  // SCRAPE_ERROR
  error_frag_type?: number
  error_frag_name?: string
}

const ERROR_LABELS: Record<string, string> = {
  text: '文字',
  emoji: '表情',
  image: '图片',
  at: '@',
  link: '链接',
  tiebaplus: '推广',
  video: '视频',
  voice: '语音',
}

export function ContentRenderer({
  contents,
  forumName,
  mediaFiles,
}: {
  contents: string
  forumName: string
  mediaFiles: string[]
}) {
  let frags: ContentFrag[]
  try {
    const parsed = JSON.parse(contents)
    if (!Array.isArray(parsed)) return <span>{contents}</span>
    frags = parsed
  } catch {
    return <span>{contents}</span>
  }

  if (frags.length === 0) return null

  return (
    <>
      {frags.map((frag, i) => (
        <FragRenderer key={i} frag={frag} forumName={forumName} mediaFiles={mediaFiles} />
      ))}
    </>
  )
}

/** Archived copy of a downloaded file, if the scraper saved one for this thread. */
function archivedUrl(forumName: string, mediaFiles: string[], filename?: string): string | undefined {
  if (!filename) return undefined
  const path = mediaFiles.find((f) => f.endsWith(`/${filename}`)) ?? mediaFiles.find((f) => f.includes(filename))
  return path ? getMediaUrl(forumName, path) : undefined
}

/**
 * Tieba's built-in emoticons are not archived; they load from Tieba's static host
 * and fall back to the text label (e.g. "[滑稽]") when offline.
 */
function Emoji({ id, desc }: { id?: string; desc?: string }) {
  const [failed, setFailed] = useState(false)
  const label = desc || id || ''
  if (id && /^image_emoticon\d*$/.test(id) && !failed) {
    return (
      <img
        src={`https://tb2.bdstatic.com/tb/editor/images/client/${id}.png`}
        alt={`[${label}]`}
        title={label}
        className="inline-block h-auto w-auto align-middle"
        style={{ maxHeight: '30px', maxWidth: '30px' }}
        onError={() => setFailed(true)}
      />
    )
  }
  return <span title={id}>[{label}]</span>
}

function safeDecode(value: string): string {
  try {
    return decodeURIComponent(value)
  } catch {
    return value
  }
}

function formatDuration(seconds?: number): string {
  if (!seconds) return ''
  const m = Math.floor(seconds / 60)
  const s = Math.round(seconds % 60)
  return m ? `${m}′${String(s).padStart(2, '0')}″` : `${s}″`
}

function FragRenderer({
  frag,
  forumName,
  mediaFiles,
}: {
  frag: ContentFrag
  forumName: string
  mediaFiles: string[]
}) {
  switch (frag.type) {
    case FragType.TEXT:
      if (frag.text === '\n') return <br />
      return <span>{frag.text}</span>

    case FragType.EMOJI:
      return <Emoji id={frag.id} desc={frag.desc} />

    case FragType.IMAGE: {
      const src = archivedUrl(forumName, mediaFiles, frag.filename) ?? frag.tb_origin_src
      if (!src) return null
      return (
        <img
          src={src}
          alt=""
          className="my-[6px] block max-w-full"
          style={{
            maxHeight: '500px',
            width: frag.show_width ? `${Math.min(frag.show_width, 580)}px` : undefined,
          }}
          loading="lazy"
        />
      )
    }

    case FragType.AT: {
      const name = (frag.text || '').replace(/^@/, '')
      return (
        <a
          href={`https://tieba.baidu.com/home/main?un=${encodeURIComponent(name)}`}
          target="_blank"
          rel="noreferrer"
          className="text-[#4096ff] hover:underline"
        >
          @{name}
        </a>
      )
    }

    case FragType.LINK: {
      const href = frag.raw_url || (frag.text ? safeDecode(frag.text) : '')
      if (!href) return null
      return (
        <a href={href} className="text-[#4096ff] hover:underline" target="_blank" rel="noreferrer">
          {frag.title || href}
        </a>
      )
    }

    case FragType.TIEBAPLUS:
      if (!frag.text) return null
      return frag.url ? (
        <a href={frag.url} className="text-[#4096ff] hover:underline" target="_blank" rel="noreferrer">
          {frag.text}
        </a>
      ) : (
        <span>{frag.text}</span>
      )

    case FragType.VIDEO: {
      const src = archivedUrl(forumName, mediaFiles, frag.filename) ?? frag.tb_origin_src
      const poster = archivedUrl(forumName, mediaFiles, frag.cover_filename) ?? frag.tb_origin_cover_src
      if (!src) return <span className="text-[#888]">[视频]</span>
      return (
        <video
          src={src}
          poster={poster}
          controls
          preload="metadata"
          className="my-[6px] block max-w-full rounded-[4px] bg-black"
          style={{ maxHeight: '400px', objectFit: 'contain' }}
        />
      )
    }

    case FragType.VOICE: {
      const src = archivedUrl(forumName, mediaFiles, frag.filename) ?? frag.tb_origin_src
      if (!src) return <span className="text-[#888]">[语音 {formatDuration(frag.duration)}]</span>
      return (
        <span className="my-[4px] inline-flex items-center gap-[8px] align-middle">
          <audio src={src} controls preload="none" className="h-[32px]" />
          {frag.duration ? <span className="text-[12px] text-[#888]">{formatDuration(frag.duration)}</span> : null}
        </span>
      )
    }

    case FragType.SCRAPE_ERROR: {
      const what = ERROR_LABELS[frag.error_frag_name || ''] || '内容'
      return (
        <span className="my-[4px] inline-block rounded border border-[#ffccc7] bg-[#fff2f0] px-[8px] py-[2px] text-[12px] text-[#cf1322]">
          [{what}抓取失败]
        </span>
      )
    }

    default:
      return frag.text ? <span>{frag.text}</span> : null
  }
}
