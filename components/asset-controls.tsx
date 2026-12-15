'use client'

import { useRef, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { Check, ChevronDown, Loader2, Mail, X } from 'lucide-react'
import { useLocale } from '@/lib/i18n'
import type { AssetKind } from '@/lib/data-service'

const strategies = [
  { id: 'tea_radical_nature', name: 'Tea' },
  { id: 'fuzzy_ma', name: 'Fuzzy' },
] as const
const kinds = ['etf', 'stock'] as const
type StrategyID = typeof strategies[number]['id']
type Settings = Record<StrategyID, Record<AssetKind, boolean>>
type Change = { strategy: StrategyID; kind: AssetKind; enabled: boolean }

export function useAssetKind(): AssetKind {
  return useSearchParams().get('asset') === 'stock' ? 'stock' : 'etf'
}

export function viewHref(path: string, kind: AssetKind) {
  return kind === 'stock' ? path + '?asset=stock' : path
}

async function settings(change?: Change): Promise<Settings> {
  const res = await fetch('/api/notifications', {
    method: change ? 'POST' : 'GET',
    cache: 'no-store',
    headers: change ? { 'Content-Type': 'application/json', 'X-Quant-UI': 'preferences' } : {},
    body: change ? JSON.stringify(change) : undefined,
    signal: AbortSignal.timeout(12000),
  })
  if (!res.ok) throw new Error('preferences')
  const result = await res.json()
  if (!strategies.every(s => kinds.every(k => typeof result?.[s.id]?.[k] === 'boolean'))) {
    throw new Error('preferences')
  }
  return result
}

export function AssetControls() {
  const kind = useAssetKind()
  const router = useRouter()
  const pathname = usePathname()
  const zh = useLocale() === 'zh'
  const modal = useRef<HTMLDialogElement>(null)
  const [prefs, setPrefs] = useState<Settings | null>(null)
  const [busy, setBusy] = useState('')
  const [feedback, setFeedback] = useState('')
  const [failed, setFailed] = useState(false)
  const title = zh ? '邮件提醒' : 'Email alerts'
  const label = (k: AssetKind) => k === 'etf' ? 'ETF' : zh ? '股票' : 'Stocks'

  async function sync(change?: Change) {
    if (busy) return
    setBusy(change ? change.strategy + change.kind : 'read')
    setFailed(false)
    setFeedback('')
    if (!change) setPrefs(null)
    try {
      const next = await settings(change)
      setPrefs(next)
      if (change) {
        const name = strategies.find(s => s.id === change.strategy)!.name
        setFeedback(name + ' · ' + label(change.kind) + (change.enabled
          ? zh ? ' 提醒已开启' : ' alerts enabled'
          : zh ? ' 提醒已关闭' : ' alerts disabled'))
      }
    } catch {
      setFailed(true)
      setPrefs(null)
      setFeedback(zh ? '未能确认服务器设置，请重新读取。' : 'Could not confirm settings. Please reload.')
    } finally {
      setBusy('')
    }
  }

  return (
    <div className="flex flex-wrap gap-2 items-center text-sm">
      <label className="relative inline-flex items-center rounded-xl border border-border bg-muted/20 pl-3">
        <span className="text-terminal-muted text-xs">{zh ? '显示' : 'View'}</span>
        <select aria-label={zh ? '显示资产类型' : 'Asset type'} value={kind}
          onChange={e => router.replace(viewHref(pathname, e.target.value as AssetKind) + window.location.hash, { scroll: false })}
          className="cursor-pointer appearance-none bg-transparent pl-3 pr-9 py-2.5 font-medium text-foreground rounded-lg focus-visible:outline-quant-cyan">
          {kinds.map(k => <option className="bg-background text-foreground" value={k} key={k}>{label(k)}</option>)}
        </select>
        <ChevronDown className="pointer-events-none absolute right-3 w-4 h-4 text-terminal-muted" />
      </label>
      <button type="button" aria-haspopup="dialog" onClick={() => { modal.current?.showModal(); void sync() }}
        className="inline-flex gap-2 items-center border border-border rounded-xl px-3.5 py-2.5 hover:border-quant-cyan/50 hover:bg-quant-cyan/5 transition-colors">
        <Mail className="w-4 h-4 text-quant-cyan" />{title}
      </button>
      <dialog ref={modal} aria-labelledby="notification-heading"
        onCancel={e => { if (busy && busy !== 'read') e.preventDefault() }}
        className="m-auto w-[min(92vw,440px)] rounded-2xl p-0 text-foreground bg-background border border-border shadow-2xl backdrop:bg-black/45 backdrop:backdrop-blur-sm">
        <div className="p-5 sm:p-6">
          <div className="flex justify-between items-center">
            <h2 id="notification-heading" className="flex gap-2 items-center text-lg font-semibold">
              <Mail className="h-5 w-5 text-quant-cyan" />{title}
            </h2>
            <button type="button" aria-label={zh ? '关闭' : 'Close'} disabled={!!busy && busy !== 'read'}
              onClick={() => modal.current?.close()} className="p-2 rounded-lg hover:bg-muted/40"><X className="w-4 h-4" /></button>
          </div>
          <p className="text-terminal-muted mt-2 leading-6 text-xs">
            {zh ? '交易日 17:30 任务结束后，有交易点才发信。每个开关同时控制买卖点、止损和止盈提醒。'
                : 'After the 17:30 trading-day run, send only when a signal, stop or take-profit occurs.'}
          </p>
          {prefs && <table className="my-4 w-full text-center">
            <thead><tr className="border-b border-border text-terminal-muted text-xs">
              <th className="text-left font-normal py-3">{zh ? '策略' : 'Strategy'}</th>
              {kinds.map(k => <th key={k} className="font-medium">{label(k)}</th>)}
            </tr></thead>
            <tbody>{strategies.map(s => <tr key={s.id} className="border-b border-border">
              <th scope="row" className="text-left py-4 font-semibold">{s.name}</th>
              {kinds.map(k => {
                const on = prefs[s.id][k]
                return <td key={k}>
                  <button type="button" role="switch" aria-checked={on} aria-label={s.name + ' ' + label(k) + ' ' + title}
                    disabled={!!busy} onClick={() => void sync({strategy:s.id, kind:k, enabled:!on})}
                    className="inline-flex items-center justify-center gap-1.5 rounded-lg py-2 px-1 disabled:opacity-60 focus-visible:outline-quant-cyan">
                    <span className={'flex h-5 w-9 rounded-full p-0.5 transition-colors ' + (on ? 'bg-teal-600' : 'bg-slate-400')}>
                      <span className={'w-4 h-4 rounded-full bg-white shadow transition-transform ' + (on ? 'translate-x-4' : '')} />
                    </span>
                    <span className="text-xs">{on ? zh ? '开' : 'On' : zh ? '关' : 'Off'}</span>
                  </button>
                </td>
              })}
            </tr>)}</tbody>
          </table>}
          <div role="status" aria-live="polite" className="min-h-8 flex gap-2 items-center text-xs">
            {busy ? <><Loader2 className="w-4 h-4 animate-spin" />{busy === 'read' ? (zh ? '读取中' : 'Loading') : (zh ? '保存中' : 'Saving')}</>
              : failed ? <><span className="text-quant-red">{feedback}</span><button type="button" className="underline" onClick={() => void sync()}>{zh ? '重试' : 'Retry'}</button></>
              : feedback ? <><Check className="w-4 h-4 text-quant-green" />{feedback}</>
              : <span className="text-terminal-muted">{zh ? '自动保存到服务器，所有设备共用。策略运行和持仓记录不受影响。' : 'Auto-saved for all devices. Strategies and positions keep updating.'}</span>}
          </div>
        </div>
      </dialog>
    </div>
  )
}
