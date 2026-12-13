// Small dependency-free SVG line chart. Missing values (null) break the line instead of being drawn as zero.

const W = 420;
const H = 170;
const PAD = { left: 52, right: 12, top: 14, bottom: 34 };

export default function LineChart({ title, points, format = (v) => String(v) }) {
  const values = points.map((p) => p.y).filter((v) => v !== null && v !== undefined);
  if (values.length === 0) {
    return (
      <figure className="chart">
        <figcaption>{title}</figcaption>
        <p className="muted">No values recorded.</p>
      </figure>
    );
  }
  const lo = Math.min(0, ...values);
  const hi = Math.max(...values) || 1;
  const x = (i) => PAD.left + (points.length === 1 ? (W - PAD.left - PAD.right) / 2 : (i * (W - PAD.left - PAD.right)) / (points.length - 1));
  const y = (v) => PAD.top + (1 - (v - lo) / (hi - lo)) * (H - PAD.top - PAD.bottom);

  const segments = [];
  let current = [];
  points.forEach((p, i) => {
    if (p.y === null || p.y === undefined) {
      if (current.length) segments.push(current);
      current = [];
    } else {
      current.push([x(i), y(p.y)]);
    }
  });
  if (current.length) segments.push(current);

  return (
    <figure className="chart">
      <figcaption>{title}</figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
        <line x1={PAD.left} x2={W - PAD.right} y1={y(lo)} y2={y(lo)} className="axis" />
        <line x1={PAD.left} x2={PAD.left} y1={PAD.top} y2={y(lo)} className="axis" />
        <text x={PAD.left - 6} y={y(hi) + 4} textAnchor="end">{format(hi)}</text>
        <text x={PAD.left - 6} y={y(lo) + 4} textAnchor="end">{format(lo)}</text>
        {segments.map((segment, i) => (
          <polyline key={i} points={segment.map((p) => p.join(",")).join(" ")} className="line" />
        ))}
        {points.map((p, i) =>
          p.y === null || p.y === undefined ? null : (
            <circle key={i} cx={x(i)} cy={y(p.y)} r="3.5" className="dot">
              <title>{`${p.x}: ${format(p.y)}`}</title>
            </circle>
          ),
        )}
        {points.map((p, i) => (
          <text key={`l${i}`} x={x(i)} y={H - 12} textAnchor="middle" className="tick">
            {p.x.replace("_", " ")}
          </text>
        ))}
      </svg>
    </figure>
  );
}
