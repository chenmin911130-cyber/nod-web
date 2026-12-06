/**
 * App-consistent NodPilot brand marks matching ios-native DesignSystem:
 * - NodMark: the obsidian + champagne-gold soundwave ring + coral-red record dot AppIcon
 * - NodWordmark: V4 "Live Dot" wordmark ("NodPılot" in SF Pro Rounded with coral-red dot over ı)
 */
export default function NodMark({ size = 34 }: { size?: number }) {
  const radius = Math.round(size * 0.265)
  return (
    <span
      className="nod-brand-icon"
      style={{ width: size, height: size, borderRadius: radius }}
      aria-hidden="true"
    >
      <img src="/app-icon.png" alt="" width={size} height={size} />
    </span>
  )
}

export function NodWordmark({ size = 21 }: { size?: number }) {
  return (
    <span className="nod-wordmark" style={{ fontSize: size }} aria-label="NodPilot">
      <span aria-hidden="true">
        NodP
        <span className="nod-wordmark-i">
          ı<span className="nod-wordmark-dot" />
        </span>
        lot
      </span>
    </span>
  )
}
