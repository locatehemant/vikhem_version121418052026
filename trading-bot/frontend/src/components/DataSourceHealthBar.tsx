/**
 * DataSourceHealthBar — compact bar showing health of all data sources.
 * Fetches from /api/data/source-health and displays colored badges.
 */
import React, { useEffect, useState } from 'react'
import { dataSourcesApi } from '@/api'

interface SourceStatus {
  name: string
  is_healthy: boolean
  consecutive_failures: number
  last_error: string
  uptime_pct: number
}

export const DataSourceHealthBar: React.FC = () => {
  const [sources, setSources] = useState<SourceStatus[]>([])

  useEffect(() => {
    const fetch = async () => {
      try {
        const { data } = await dataSourcesApi.getSourceHealth()
        setSources(data?.sources ?? [])
      } catch {
        // Endpoint may not exist yet — degrade gracefully
      }
    }
    fetch()
    const interval = setInterval(fetch, 30_000)
    return () => clearInterval(interval)
  }, [])

  if (sources.length === 0) return null

  return (
    <div style={{
      display: 'flex',
      gap: 12,
      padding: '8px 16px',
      background: '#111827',
      borderRadius: 8,
      alignItems: 'center',
      flexWrap: 'wrap',
    }}>
      <span style={{ fontSize: 11, color: '#9ca3af', fontWeight: 600 }}>Data Sources:</span>
      {sources.map((s) => (
        <div
          key={s.name}
          title={s.is_healthy ? `${s.uptime_pct}% uptime` : `Error: ${s.last_error}`}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            padding: '3px 10px',
            borderRadius: 4,
            background: s.is_healthy ? '#064e3b' : '#7f1d1d',
            fontSize: 11,
            color: s.is_healthy ? '#34d399' : '#fca5a5',
            fontWeight: 500,
          }}
        >
          <span style={{
            width: 6,
            height: 6,
            borderRadius: '50%',
            background: s.is_healthy ? '#34d399' : '#f87171',
            display: 'inline-block',
          }} />
          {s.name.toUpperCase()}
          {!s.is_healthy && s.consecutive_failures > 0 && (
            <span style={{ fontSize: 9, opacity: 0.8 }}>({s.consecutive_failures} failures)</span>
          )}
        </div>
      ))}
    </div>
  )
}
