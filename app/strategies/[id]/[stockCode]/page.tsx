'use client'

import { useAssetKind, viewHref } from '@/components/asset-controls'

import { useState, useEffect, useMemo } from 'react'
import Link from 'next/link'
import { ArrowLeft, BarChart3, AlertTriangle } from 'lucide-react'
import { useT, useStrategyName, useStrategyDesc } from '@/lib/i18n'

import { Badge } from '@/components/ui/badge'
import { GlassCard, GlassCardHeader, GlassCardContent } from '@/components/glass-card'
import { AssetChart } from '@/components/asset-chart'
import { fetchStrategies, fetchStockDetail } from '@/lib/data-service'
import type { StockDetailResponse } from '@/lib/data-service'
import type { Strategy } from '@/types/strategy'

// ── Sort types ────────────────────────────────────────────────────

type TradeSortKey = 'stopLossPrice' | 'entryTime' | 'exitTime' | 'entryPrice' | 'exitPrice' | 'pnlPct' | 'isHolding'
type TradeSortDir = 'asc' | 'desc'

function TradeSortIcon({ columnKey, sortKey, sortDir }: { columnKey: TradeSortKey; sortKey: TradeSortKey | null; sortDir: TradeSortDir }) {
  if (sortKey !== columnKey) {
    return (
      <span className="inline-flex flex-col ml-1 leading-[0.35] text-[7px] text-terminal-muted/20">
        <span>▲</span>
        <span>▼</span>
      </span>
    )
  }
  return (
    <span className="inline-block ml-1 text-[8px] text-quant-cyan">
      {sortDir === 'asc' ? '▲' : '▼'}
    </span>
  )
}

export default function StockDetailPage({ params }: { params: { id: string; stockCode: string } }) {
  const asset = useAssetKind()
  const t = useT('stockDetail')
  const tc = useT('common')
  const sn = useStrategyName()
  const sd = useStrategyDesc()

  const [strategy, setStrategy] = useState<Strategy | null>(null)
  const [detail, setDetail] = useState<StockDetailResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const [showMA5, setShowMA5] = useState(true)
  const [showMA10, setShowMA10] = useState(true)
  const [showMA20, setShowMA20] = useState(true)
  const [showFlow, setShowFlow] = useState(true)
  const [showMACD, setShowMACD] = useState(true)
  const [tradeSortKey, setTradeSortKey] = useState<TradeSortKey | null>(null)
  const [tradeSortDir, setTradeSortDir] = useState<TradeSortDir>('asc')

  const isFuzzy = params.id === 'fuzzy_ma' || params.id === 'fuzzy-bayesian'

  const TRADE_COLUMNS = useMemo(() => [
    { label: t('tableEntry'),     sortKey: 'entryTime' as TradeSortKey },
    { label: t('tableExit'),      sortKey: 'exitTime' as TradeSortKey },
    { label: t('tableEntryPrice'), sortKey: 'entryPrice' as TradeSortKey },
    { label: t('tableExitPrice'), sortKey: 'exitPrice' as TradeSortKey },
    { label: t('atrStopLoss'), sortKey: 'stopLossPrice' as TradeSortKey },
    { label: t('tablePnl'),       sortKey: 'pnlPct' as TradeSortKey },
    { label: t('tableStatus'),    sortKey: 'isHolding' as TradeSortKey },
  ], [t])

  useEffect(() => {
    async function load() {
      setLoading(true)
      const [stratRes, detailRes] = await Promise.all([
        fetchStrategies(asset),
        fetchStockDetail(params.id, params.stockCode),
      ])
      if (stratRes.error) { setError(stratRes.error); setLoading(false); return }
      setStrategy(stratRes.data!.find((s) => s.id === params.id) || null)

      if (detailRes.error) { setError(detailRes.error); setLoading(false); return }
      setDetail(detailRes.data!)
      setLoading(false)
    }
    load()
  }, [params.id, params.stockCode, asset])

  // avmood: use real data from API only (no mock)
  const avmoodData = useMemo(() => {
    if (!isFuzzy || !detail) return null
    return detail.avmoodData?.length ? detail.avmoodData : null
  }, [isFuzzy, detail])

  const stopLossPrice = detail?.trades[detail.trades.length-1]?.stopLossPrice ?? null

  const handleTradeSort = (key: TradeSortKey) => {
    if (tradeSortKey === key) {
      setTradeSortDir(tradeSortDir === 'asc' ? 'desc' : 'asc')
    } else {
      setTradeSortKey(key)
      setTradeSortDir('asc')
    }
  }

  const sortedTrades = useMemo(() => {
    if (!detail || !tradeSortKey) return detail?.trades ?? []
    return [...detail.trades].sort((a, b) => {
      const aVal = a[tradeSortKey]
      const bVal = b[tradeSortKey]

      let cmp = 0
      if (aVal == null && bVal == null) cmp = 0
      else if (aVal == null) cmp = 1
      else if (bVal == null) cmp = -1
      else if (typeof aVal === 'string') cmp = aVal.localeCompare(bVal as string)
      else if (typeof aVal === 'number') cmp = aVal - (bVal as number)
      else if (typeof aVal === 'boolean') cmp = (aVal ? 1 : 0) - ((bVal as boolean) ? 1 : 0)

      return tradeSortDir === 'asc' ? cmp : -cmp
    })
  }, [detail, tradeSortKey, tradeSortDir])

  if (loading) {
    return (
      <div className="container mx-auto px-4 py-20 flex items-center justify-center min-h-[60vh]">
        <div className="text-center"><div className="w-8 h-8 border-2 border-quant-cyan border-t-transparent rounded-full animate-spin mx-auto mb-4" /><p className="text-terminal-muted font-mono text-sm">{tc('loading')}</p></div>
      </div>
    )
  }

  if (error || !detail) {
    return (
      <div className="container mx-auto px-4 py-20">
        <Link href={viewHref(`/strategies/${params.id}`, asset)} className="inline-flex items-center gap-2 text-terminal-muted hover:text-quant-cyan transition-colors text-sm mb-6">
          <ArrowLeft className="w-4 h-4" /> {t('backTo')} {strategy ? sn(strategy.id, strategy.name) : 'Strategy'}
        </Link>
        <div className="glass-card-variant p-8 text-center border-quant-red/30">
          <AlertTriangle className="w-8 h-8 text-quant-red mx-auto mb-3" />
          <p className="text-quant-red font-mono text-sm font-semibold mb-2">{t('dataLoadFailed')}</p>
          <p className="text-terminal-muted text-xs font-mono">{error}</p>
        </div>
      </div>
    )
  }

  const latestPrice = detail.priceData.length > 0 ? detail.priceData[detail.priceData.length - 1].close : 0
  const openPosition = detail.trades.find((t) => t.isHolding)
  const latestTrade = detail.trades[detail.trades.length-1]
  const latestPnl = openPosition?.pnlPct ?? detail.trades.filter(t => !t.isHolding && t.pnlPct != null).pop()?.pnlPct ?? null

  // pnlPct from API is already in percentage (e.g. 5.0 = 5%)
  const pct = (v: number | null | undefined): string => {
    if (v == null) return '—'
    return `${v >= 0 ? '+' : ''}${v.toFixed(2)}%`
  }

  return (
    <div className="container mx-auto px-4 py-12">
      <div className="flex items-center justify-between mb-4">
        <Link href={viewHref(`/strategies/${params.id}`, asset)} className="inline-flex items-center gap-2 text-terminal-muted hover:text-quant-cyan transition-colors text-sm">
          <ArrowLeft className="w-4 h-4" /> {t('backTo')} {strategy ? sn(strategy.id, strategy.name) : 'Strategy'}
        </Link>
      </div>

      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-8">
        <div>
          <div className="flex items-center gap-3 mb-1">
            <h1 className="text-3xl font-display font-bold">{params.stockCode}</h1>
            <Badge variant={openPosition ? 'success' : 'outline'}>{openPosition ? t('holding') : latestTrade?.historical ? t('history') : t('closed')}</Badge>
          </div>
          <p className="text-terminal-muted text-sm">{strategy ? sn(strategy.id, strategy.name) : params.id} · {detail.stockCode}</p>
        </div>

      </div>

      <div className="grid grid-cols-2 md:grid-cols-5 gap-4 mb-8">
        {[
          { label: t('latestPrice'), value: latestPrice.toFixed(4) },
          { label: openPosition ? t('floatPnLShort') : t('lastTrade'), value: pct(latestPnl), color: (latestPnl ?? 0) >= 0 ? 'text-quant-green' : 'text-quant-red' },
          { label: t('totalPnL'), value: `${detail.stats.totalPnlPct >= 0 ? '+' : ''}${detail.stats.totalPnlPct.toFixed(2)}%`, color: detail.stats.totalPnlPct >= 0 ? 'text-quant-green' : 'text-quant-red' },
          { label: t('winRate'), value: `${detail.stats.winRate.toFixed(1)}%`, color: 'text-quant-cyan' },
          { label: t('trades'), value: `${detail.stats.totalTrades}/${detail.stats.winCount}` },
        ].map((m) => (
          <GlassCard key={m.label} variant="subtle" className="p-4 text-center">
            <p className="text-[10px] text-terminal-muted uppercase tracking-wider mb-1">{m.label}</p>
            <p className={`font-mono font-bold text-lg ${m.color || 'text-foreground'}`}>{m.value}</p>
          </GlassCard>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-6 mb-8">
        <div className="lg:col-span-3">
          <GlassCard variant="subtle" className="p-5">
            <GlassCardHeader>
              <BarChart3 className="w-4 h-4 text-quant-cyan" />
              <span className="text-sm font-display font-semibold">{params.stockCode} {t('klineChart')}</span>
            </GlassCardHeader>
            <GlassCardContent>
              <div className="flex items-center gap-2 mb-3 flex-wrap">
                <span className="text-[10px] font-mono text-terminal-muted mr-1">{t('indicators')}</span>
                <Tgl label="MA5" color="#636EFA" on={showMA5} toggle={() => setShowMA5(!showMA5)} />
                <Tgl label="MA10" color="#FFA15A" on={showMA10} toggle={() => setShowMA10(!showMA10)} />
                <Tgl label="MA20" color="#B6E880" on={showMA20} toggle={() => setShowMA20(!showMA20)} />
                <Tgl label={t('flowTitle')} color="#0d9488" on={showFlow} toggle={() => setShowFlow(!showFlow)} />
                <Tgl label="MACD" on={showMACD} toggle={() => setShowMACD(!showMACD)} />
              </div>
              <AssetChart key={params.id + params.stockCode} signals={detail.signals} flow={detail.fundFlow} showFlow={showFlow}
                priceData={detail.priceData} trades={detail.trades}
                isFuzzy={isFuzzy} avmoodData={avmoodData} stopLossPrice={stopLossPrice}
                showMA5={showMA5} showMA10={showMA10} showMA20={showMA20} showMACD={showMACD} />
            </GlassCardContent>
          </GlassCard>
        </div>

        <div className="lg:col-span-1 space-y-4">
          <GlassCard variant="subtle" className="p-5">
            <h3 className="font-display font-semibold text-sm mb-3">{t('positionStatus')}</h3>
            {openPosition ? (
              <div className="space-y-3">
                <R label={t('entryPrice')} v={openPosition.entryPrice?.toFixed(4)} />
                <R label={t('currentPrice')} v={latestPrice.toFixed(4)} />
                <R label={t('units')} v={String(openPosition.quantity ?? '—')} mono />
                <R label={t('entryTime')} v={openPosition.entryTime?.substring(0, 10)} mono />
                <div className="flex justify-between text-sm pt-2 border-t border-border">
                  <span className="text-terminal-muted">{t('floatPnL')}</span>
                  <span className={`font-mono font-bold ${(openPosition.pnlPct ?? 0) >= 0 ? 'text-quant-green' : 'text-quant-red'}`}>
                    {pct(openPosition?.pnlPct)}
                  </span>
                </div>
                {openPosition.pendingExit && <p className="text-quant-amber text-xs">{t('pendingExit')}</p>}
                {stopLossPrice == null && <p className="text-terminal-muted text-xs">{t('atrMissing')}</p>}
                {stopLossPrice && (
                  <div className="mt-2 p-2 rounded-lg bg-quant-amber/5 border border-quant-amber/20">
                    <div className="flex items-center gap-1.5 text-quant-amber text-xs"><AlertTriangle className="w-3 h-3" /><span className="font-mono">{t('atrStopLoss')}</span></div>
                    <p className="font-mono text-sm font-bold text-quant-amber mt-1">{stopLossPrice.toFixed(4)}</p>
                    <p className="text-[11px] text-terminal-muted mt-1">{t('frozenHint')}</p>
                    {params.id === 'tea_radical_nature' && <>
                      <R label={t('armAt')} v={(openPosition.entryPrice * 1.1).toFixed(4)} mono />
                      {openPosition.peakPrice != null && <R label={t('peak')} v={openPosition.peakPrice.toFixed(4)} mono />}
                      <R label={t('teaLine')} v={openPosition.trailPrice?.toFixed(4) ?? t('waiting')} mono />
                    </>}
                  </div>
                )}
              </div>
            ) : (
              <div className="space-y-2">
                {latestTrade?.historical && <p className="text-xs text-quant-amber">{t('archiveHint')}</p>}
                {latestTrade?.stopLossPrice != null && <R label={t('atrStopLoss')} v={latestTrade.stopLossPrice.toFixed(4)} mono />}
                {latestTrade?.trailPrice != null && <R label={t('teaLine')} v={latestTrade.trailPrice.toFixed(4)} mono />}
                <R label={t('totalTrades')} v={`${detail.stats.totalTrades}${t('tradeUnit')}`} />
                <R label={t('profitTrades')} v={`${detail.stats.winCount}${t('tradeUnit')}`} c="text-quant-green" />
                <R label={t('lossTrades')} v={`${detail.stats.totalTrades - detail.stats.winCount}${t('tradeUnit')}`} c="text-quant-red" />
              </div>
            )}
          </GlassCard>

          <GlassCard variant="subtle" className="p-5">
            <h3 className="font-display font-semibold text-sm mb-3">{t('signalSummary')}</h3>
            <R label={t('totalSignals')} v={`${detail.signals.length}`} />
            <R label={t('buySignals')} v={`${detail.signals.filter((s) => s.type === 'buy').length}`} c="text-quant-green" />
            <R label={t('sellSignals')} v={`${detail.signals.filter((s) => s.type === 'sell').length}`} c="text-quant-red" />
            <div className="mt-3 pt-3 border-t border-border text-[10px] font-mono grid grid-cols-2 gap-1">
              <span className="text-quant-green">{t('signalLegend1')}</span><span className="text-quant-amber">{t('signalLegend2')}</span>
              <span className="text-quant-red">{t('signalLegend3')}</span><span className="text-terminal-muted">{t('signalLegend4')}</span>
            </div>
          </GlassCard>
        </div>
      </div>

      <GlassCard variant="subtle" className="p-5">
        <h3 className="font-display font-semibold text-sm mb-4">{t('tradeDetails')} ({detail.trades.length}) · {t('simulation')}</h3>
        <div className="overflow-x-auto max-h-[400px] overflow-y-auto scrollbar-thin">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-ai-card">
              <tr className="border-b border-border">
                {TRADE_COLUMNS.map((col) => (
                  <th
                    key={col.sortKey}
                    onClick={() => handleTradeSort(col.sortKey)}
                    className="text-left py-2 px-3 text-[10px] font-mono text-terminal-muted uppercase tracking-wider cursor-pointer hover:text-quant-cyan transition-colors select-none"
                  >
                    <span className="inline-flex items-center">
                      {col.label}
                      <TradeSortIcon columnKey={col.sortKey} sortKey={tradeSortKey} sortDir={tradeSortDir} />
                    </span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sortedTrades.map((tr, i) => (
                <tr key={i} className="border-b border-border/50 hover:bg-muted/20 transition-colors">
                  <td className="py-2.5 px-3 font-mono text-xs">{tr.entryTime?.substring(0, 10)}</td>
                  <td className="py-2.5 px-3 font-mono text-xs">{tr.isHolding ? '—' : tr.exitTime?.substring(0, 10)}</td>
                  <td className="py-2.5 px-3 font-mono text-xs">{tr.entryPrice?.toFixed(4)}{tr.quantity && <span className="block text-[10px] text-terminal-muted">{tr.quantity.toLocaleString('en-US')} {t('units')}</span>}</td>
                  <td className="py-2.5 px-3 font-mono text-xs">{tr.isHolding ? latestPrice.toFixed(4) : tr.exitPrice?.toFixed(4)}</td>
                  <td className="py-2.5 px-3 font-mono text-xs text-quant-amber">{tr.stopLossPrice?.toFixed(4) ?? '—'}</td>
                  <td className={`py-2.5 px-3 font-mono text-xs font-semibold ${(tr.pnlPct ?? 0) >= 0 ? 'text-quant-green' : 'text-quant-red'}`}>
                    {pct(tr.pnlPct)}
                  </td>
                  <td className="py-2.5 px-3">{tr.historical && <span className="text-terminal-muted text-xs mr-2">{t('history')}</span>}{tr.exitReason === 'historical_mark' ? t('mark') : tr.isHolding ? <span className="px-2 py-0.5 rounded-full bg-quant-green/10 text-quant-green text-[10px] font-mono">{t('holdingBadge')}</span> : <span className="px-2 py-0.5 rounded-full bg-muted/30 text-terminal-muted text-[10px] font-mono">{tr.exitReason === 'atr' ? t('atrExit') : tr.exitReason === 'tea_profit' ? t('teaExit') : t('closedBadge')}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </GlassCard>
    </div>
  )
}

function R({ label: l, v, c, mono }: { label: string; v: string; c?: string; mono?: boolean }) {
  return <div className="flex justify-between text-sm py-0.5"><span className="text-terminal-muted">{l}</span><span className={`${mono ? 'font-mono text-xs' : 'font-mono'} font-semibold ${c || 'text-foreground'}`}>{v}</span></div>
}
function Tgl({ label, color, on, toggle }: { label: string; color?: string; on: boolean; toggle: () => void }) {
  return <button onClick={toggle} className={`px-2.5 py-1 rounded-md text-[10px] font-mono border transition-all ${on ? 'bg-muted/50 border-border text-foreground' : 'bg-transparent border-transparent text-terminal-muted opacity-50'}`} style={on && color ? { borderColor: color, color } : undefined}>{label}</button>
}
