import React, { useEffect, useState } from 'react'
import { OptionsChainPanel } from '@/components/OptionsChainPanel'
import { dataSourcesApi } from '@/api'
import toast from 'react-hot-toast'

interface ChainRow {
  strike: number
  call_oi: number
  put_oi: number
  call_greeks: { delta: number; gamma: number; theta: number; vega: number; rho: number; iv: number; intrinsic_value: number; time_value: number }
  put_greeks: { delta: number; gamma: number; theta: number; vega: number; rho: number; iv: number; intrinsic_value: number; time_value: number }
}

const INSTRUMENTS = ['NIFTY', 'BANKNIFTY']

export const OptionsPage: React.FC = () => {
  const [underlying, setUnderlying] = useState('NIFTY')
  const [rows, setRows] = useState<ChainRow[]>([])
  const [spotPrice, setSpotPrice] = useState(0)
  const [maxPain, setMaxPain] = useState(0)
  const [loading, setLoading] = useState(true)
  const [source, setSource] = useState('')
  const [lastUpdated, setLastUpdated] = useState<string>('')
  const [dataTimestamp, setDataTimestamp] = useState<string>('')

  useEffect(() => {
    let cancelled = false
    const fetchChain = async () => {
      setLoading(true)
      try {
        const { data } = await dataSourcesApi.getOptionsChain(underlying)
        if (cancelled) return

        const chain = data.chain || []
        setSource(data.source || '')
        setMaxPain(data.max_pain_strike || 0)
        setDataTimestamp(data.timestamp || '')
        setLastUpdated(new Date().toLocaleTimeString())

        // Group by strike and build rows
        const strikeMap: Record<number, { call: typeof chain[0] | null; put: typeof chain[0] | null }> = {}
        let spot = 0
        for (const item of chain) {
          const strike = item.strike_price
          spot = item.underlying_price || spot
          if (!strikeMap[strike]) strikeMap[strike] = { call: null, put: null }
          if (item.option_type === 'CE') strikeMap[strike].call = item
          else strikeMap[strike].put = item
        }
        setSpotPrice(spot)

        const sorted = Object.keys(strikeMap).map(Number).sort((a, b) => a - b)
        const mapped: ChainRow[] = sorted.map((strike) => {
          const { call, put } = strikeMap[strike]
          const cg = call?.greeks || {}
          const pg = put?.greeks || {}
          return {
            strike,
            call_oi: call?.oi || 0,
            put_oi: put?.oi || 0,
            call_greeks: {
              delta: cg.delta || 0, gamma: cg.gamma || 0,
              theta: cg.theta || 0, vega: cg.vega || 0,
              rho: 0, iv: cg.iv || 0,
              intrinsic_value: Math.max(spot - strike, 0),
              time_value: 0,
            },
            put_greeks: {
              delta: pg.delta || 0, gamma: pg.gamma || 0,
              theta: pg.theta || 0, vega: pg.vega || 0,
              rho: 0, iv: pg.iv || 0,
              intrinsic_value: Math.max(strike - spot, 0),
              time_value: 0,
            },
          }
        })
        setRows(mapped)
      } catch {
        toast.error(`Failed to load options chain for ${underlying}`)
        setRows([])
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    void fetchChain()
    return () => { cancelled = true }
  }, [underlying])

  return (
    <div>
      <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginBottom: 8, flexWrap: 'wrap' }}>
        <label style={{ color: '#9ca3af', fontSize: 13 }}>Underlying:</label>
        <select
          value={underlying}
          onChange={(e) => setUnderlying(e.target.value)}
          style={{ background: '#1f2937', color: '#e5e7eb', border: '1px solid #374151', borderRadius: 4, padding: '4px 8px' }}
        >
          {INSTRUMENTS.map((i) => <option key={i} value={i}>{i}</option>)}
        </select>
        {spotPrice > 0 && <span style={{ fontSize: 13, color: '#60a5fa', fontWeight: 600 }}>Spot: ₹{spotPrice.toLocaleString('en-IN', { maximumFractionDigits: 2 })}</span>}
        {maxPain > 0 && <span style={{ fontSize: 12, color: '#fbbf24' }}>Max Pain: ₹{maxPain.toLocaleString('en-IN', { maximumFractionDigits: 0 })}</span>}
        {source && <span style={{ fontSize: 11, color: '#6b7280' }}>Source: {source}</span>}
      </div>
      {/* Timestamp info bar */}
      <div style={{ display: 'flex', gap: 16, marginBottom: 16, fontSize: 11, color: '#6b7280' }}>
        <span>📅 {new Date().toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })}</span>
        {dataTimestamp && <span>🕐 Data: {new Date(dataTimestamp).toLocaleTimeString()}</span>}
        {lastUpdated && <span>🔄 Last refreshed: {lastUpdated}</span>}
      </div>
      {loading ? (
        <div style={{ color: '#9ca3af', padding: 40, textAlign: 'center' }}>Loading options chain…</div>
      ) : rows.length === 0 ? (
        <div style={{ color: '#fbbf24', padding: 40, textAlign: 'center' }}>
          No options chain data available. Ensure NSE Live or Kite is active.
        </div>
      ) : (
        <OptionsChainPanel rows={rows} maxPainStrike={maxPain} spotPrice={spotPrice} />
      )}
    </div>
  )
}
