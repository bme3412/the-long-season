/** Typographic stand-in for a headshot: jersey number set in the team's color. */
export function textOn(hex: string): string {
  const n = parseInt(hex.replace("#", ""), 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.4 ? "#191817" : "#FAF8F3";
}

export default function PlayerBadge({ jersey, color, size = 28 }: { jersey: string | null; color: string; size?: number }) {
  return (
    <span className="pbadge" aria-hidden
      style={{ width: size, height: size, background: color, color: textOn(color), fontSize: size * (jersey && jersey.length > 1 ? 0.42 : 0.5) }}>
      {jersey ?? "–"}
    </span>
  );
}
