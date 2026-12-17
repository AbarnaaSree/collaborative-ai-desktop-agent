export default function HealthBadge({ status }: { status: string }) {
  return (
    <span className={`health-badge ${status.toLowerCase()}`}>
      <span aria-hidden="true" />
      {status}
    </span>
  )
}
