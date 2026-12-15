'use client'

import { useMemo, useState } from 'react'
import { Bar, CartesianGrid, Cell, ComposedChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useT } from '@/lib/i18n'
import type { FlowDay, PriceBar, SignalItem } from '@/lib/data-service'

type Props = {
  prices: PriceBar[]
  flow?: FlowDay[] | null
  events: SignalItem[]
  picked: number
  select: (index: number) => void
}

const color = (n?: number | null) => n == null || !n ? '#94a3b8' : n > 0 ? '#dc4940' : '#059669'
const signed = (n: number, decimals: number) => (n > 0 ? '+' : '') + n.toFixed(decimals)

export function FlowPanel({ prices, flow, events, picked, select }: Props) {
  const t = useT('stockDetail')
  const [period, setPeriod] = useState(5)
  const [share, setShare] = useState(false)
  const rows = useMemo(() => {
    const byDate = new Map(flow?.map(f => [f.time, f]))
    return prices.map(p => {
      const f = byDate.get(p.time.slice(0, 10))
      return { time: p.time, f, value: f ? (share ? f.ratio : f.net / 10000) : null }
    })
  }, [flow, prices, share])
  if (!flow?.length) {
    return <p className="py-3 text-xs text-terminal-muted border-t border-border">{t(flow == null ? 'missingFlow' : 'noFlow')}</p>
  }
  const event = events[picked]
  const prior = event?.before?.[period]
  const day = event?.time.slice(0,10)
  const marker = rows.find(r => r.time.slice(0,10) === day)
  const current = marker?.f
  const wan = (n?: number) => n == null ? '—' : signed(n/10000,1) + t('netUnit')
  const controls = 'rounded-md text-xs px-2 py-1 border transition-colors '
  const active = (ok: boolean) => controls + (ok ? 'border-blue-500/40 bg-blue-500/10 text-blue-600 dark:text-blue-300' : 'border-transparent text-terminal-muted hover:bg-muted/50')
  const metrics = [
    [t('beforeNet'), wan(prior?.net), prior?.net],
    [t('posDays'), prior?.positive == null ? '—' : prior.positive + '/' + period, null],
    [t('beforeShare'), prior?.ratio == null ? '—' : signed(prior.ratio,2) + '%', prior?.ratio],
    [t('flowSame'), wan(current?.net), current?.net],
  ] as const
  return (
    <section className="border-t border-border pt-4 pb-2" aria-label={t('flowTitle')}>
      <div className="flex flex-wrap gap-2 items-center justify-between mb-2">
        <div className="flex flex-wrap gap-2 items-baseline">
          <h3 className="text-sm font-semibold">{t('flowTitle')}</h3>
          <span className="text-[11px] text-terminal-muted">{t('flowDates')} {flow[0].time} — {flow[flow.length-1].time} · {flow.length}/{prices.length}</span>
        </div>
        <div>
          {[false,true].map(v => <button type="button" key={String(v)} className={active(share===v)}
            aria-pressed={share===v} onClick={() => setShare(v)}>{t(v ? 'flowRate' : 'flowAmount')}</button>)}
        </div>
      </div>
      <ResponsiveContainer width="100%" height={182}>
        <ComposedChart syncId="asset-bars" data={rows} margin={{ top: 12, right: 10, left: 0, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--border))" />
          <XAxis dataKey="time" tickFormatter={s => String(s).slice(5,10)} minTickGap={22}
            axisLine={false} tickLine={false} tick={{ fontSize: 10, fill:'hsl(var(--muted-foreground))' }} />
          <YAxis width={60} tickLine={false} axisLine={false} tick={{ fontSize: 10, fill:'hsl(var(--muted-foreground))' }}
            tickFormatter={v => share ? v+'%' : Math.round(v).toLocaleString('en-US')} />
          <Tooltip filterNull={false} cursor={{fill:'#3b82f6', opacity:0.12}} content={({active, payload, label}:any) => {
            if (!active || !label) return null
            const f: FlowDay | undefined = payload?.[0]?.payload?.f
            return <div className="rounded-lg border border-border bg-background p-3 shadow-md text-xs font-mono leading-5">
              <p>{String(label).slice(0,10)}</p>
              {f ? <>
                <p style={{color:color(f.net)}}>{t('dailyFlow')} {wan(f.net)}</p>
                <p>{t('flowUnit')} {signed(f.ratio,2)}%</p>
                <p>{t('flowIn')} {wan(f.inflow)}</p>
                <p>{t('flowOut')} {wan(f.outflow)}</p>
                {f.mismatch && <p className="text-amber-600">{t('quoteGap')}</p>}
              </> : <p>—</p>}
            </div>
          }} />
          <ReferenceLine y={0} stroke="#94a3b8" strokeWidth={1} />
          <Bar dataKey="value" isAnimationActive={false} name={share ? t('flowUnit') : t('netWan')}>
            {rows.map(r => <Cell key={r.time} fill={color(r.value)} />)}
          </Bar>
          {events.map((ev, i) => {
            const item = rows.find(x => x.time.slice(0,10) === ev.time.slice(0,10))
            if (!item) return null
            const stroke = i===picked ? '#2563eb' : '#94a3b8'
            return <ReferenceLine key={i} x={item.time} stroke={stroke} strokeDasharray="4 3"
              label={{ value:ev.type==='buy'?'▲':'▼', fill:stroke, fontSize:11, position:'top' }} />
          })}
        </ComposedChart>
      </ResponsiveContainer>
      <div className="text-[11px] text-terminal-muted leading-5 pb-3">{share ? t('flowUnit') : t('netWan')} · {t('flowHint')}</div>
      {event && <div className="rounded-xl bg-muted/40 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <select className="text-xs rounded-md border border-border bg-background p-1.5" aria-label={t('flowDate')}
            value={picked} onChange={ev => select(Number(ev.target.value))}>
            {events.map((s,i) => <option value={i} key={i}>{s.time.slice(0,10)} · {t(s.type==='buy'?'sBuy':'sSell')} {s.price.toFixed(2)}</option>)}
          </select>
          <span className="text-xs text-terminal-muted">{t('score')} {event.prob==null?'—':(event.prob*100).toFixed(1)+'%'}</span>
          <div className="flex flex-wrap ml-auto" role="group" aria-label={t('flowWindow')}>
            {[5,10,20].map(n => <button type="button" key={n} className={active(n===period)} aria-pressed={n===period} onClick={() => setPeriod(n)}>{t('prior',{n})}</button>)}
          </div>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mt-3">
          {metrics.map(([label, value, n]) => <div key={label}>
            <p className="text-xs text-terminal-muted">{label}</p>
            <p className="font-mono font-semibold text-sm mt-1" style={n!=null ? {color:color(n)}:undefined}>{value}</p>
          </div>)}
        </div>
        {prior?.count!==period && <p className="mt-2 text-xs text-terminal-muted">{t('partial',{n:prior?.count??0,w:period})}</p>}
        {!!prior?.mismatch && <p className="mt-2 text-xs text-amber-600">{t('flowMismatch',{n:prior.mismatch})}</p>}
        {current?.mismatch && <p className="mt-2 text-xs text-amber-600">{t('quoteGap')}</p>}
      </div>}
    </section>
  )
}
