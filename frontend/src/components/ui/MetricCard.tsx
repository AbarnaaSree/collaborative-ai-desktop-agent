import type { ReactNode } from 'react'

interface MetricCardProps {
  title: string
  value: string
  change: string
  icon: ReactNode
  color: string
}

export default function MetricCard({ title, value, change, icon, color }: MetricCardProps) {
  return (
    <div className="metric-card">
      <div className={`metric-icon ${color}`} aria-hidden="true">{icon}</div>
      <p>{title}</p>
      <div className="metric-value">{value}</div>
      <span className="metric-change">{change}</span>
    </div>
  )
}
