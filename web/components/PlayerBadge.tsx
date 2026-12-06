export function textOn(hex: string): string {
  const n = parseInt(hex.replace("#", ""), 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.4 ? "#191817" : "#FAF8F3";
}

/** Player icon: the flag of the player's country of birth (the only nationality field the data has), drawn
 *  as a circle. Falls back to the jersey number in the team color when the birthplace isn't known. */
export default function PlayerBadge({ jersey, color, size = 28, country, countryCode }: {
  jersey: string | null; color: string; size?: number; country?: string | null; countryCode?: string | null;
}) {
  if (countryCode) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img className="pflag" src={`/flags/${countryCode}.svg`} alt="" width={size} height={size}
        title={country ? `Born in ${country}` : undefined} style={{ width: size, height: size }} />
    );
  }
  return (
    <span className="pbadge" aria-hidden
      style={{ width: size, height: size, background: color, color: textOn(color), fontSize: size * (jersey && jersey.length > 1 ? 0.42 : 0.5) }}>
      {jersey ?? "–"}
    </span>
  );
}
