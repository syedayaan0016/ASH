import React from 'react';

/** Lightweight SVG charts drawn from real data — no charting library, no WebGL. */
export function BarChart({ data, height = 170, label = 'value' }: {
  data: { label: string; value: number }[]; height?: number; label?: string;
}) {
  const max = Math.max(1, ...data.map((d) => d.value));
  return <div style={{ width: '100%', overflowX: 'auto' }}>
    <svg viewBox={`0 0 ${Math.max(320, data.length * 48)} ${height}`} width="100%" height={height} role="img" aria-label={`Bar chart of ${label}`}>
      <defs>
        <linearGradient id="pp-bar" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#76D7FF" /><stop offset="100%" stopColor="#36A9FF" stopOpacity="0.35" />
        </linearGradient>
      </defs>
      {data.map((d, i) => {
        const w = 30, gap = Math.max(320, data.length * 48) / Math.max(1, data.length);
        const x = i * gap + gap / 2 - w / 2;
        const h = Math.max(4, (d.value / max) * (height - 46));
        return <g key={i}>
          <rect x={x} y={height - 28 - h} width={w} height={h} rx="7" fill="url(#pp-bar)" />
          <text x={x + w / 2} y={height - 9} textAnchor="middle" fontSize="10" fill="#6F8098">{d.label}</text>
          <text x={x + w / 2} y={height - 34 - h} textAnchor="middle" fontSize="10" fill="#A3B1C6">{d.value}</text>
        </g>;
      })}
    </svg>
  </div>;
}

export function LineChart({ data, height = 170 }: { data: { label: string; value: number }[]; height?: number }) {
  const width = Math.max(320, data.length * 44);
  const max = Math.max(1, ...data.map((d) => d.value));
  const step = width / Math.max(1, data.length - 1 || 1);
  const points = data.map((d, i) => `${i * step},${height - 30 - (d.value / max) * (height - 60)}`).join(' ');
  return <div style={{ width: '100%', overflowX: 'auto' }}>
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" height={height} role="img" aria-label="Trend chart">
      <defs><linearGradient id="pp-line" x1="0" y1="0" x2="1" y2="0"><stop stopColor="#36A9FF" /><stop offset="1" stopColor="#76D7FF" /></linearGradient></defs>
      <polyline points={points} fill="none" stroke="url(#pp-line)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
      {data.map((d, i) => <g key={i}>
        <circle cx={i * step} cy={height - 30 - (d.value / max) * (height - 60)} r="4" fill="#76D7FF" stroke="#070B14" strokeWidth="2" />
        <text x={i * step} y={height - 8} textAnchor="middle" fontSize="10" fill="#6F8098">{d.label}</text>
      </g>)}
    </svg>
  </div>;
}

export function Donut({ value, total, label, color = '#36A9FF' }: { value: number; total: number; label: string; color?: string }) {
  const pct = total ? Math.round((value / total) * 100) : 0;
  const radius = 42, circumference = 2 * Math.PI * radius;
  return <div style={{ display: 'flex', alignItems: 'center', gap: 18 }}>
    <svg width="112" height="112" viewBox="0 0 112 112" role="img" aria-label={`${label}: ${pct}%`}>
      <circle cx="56" cy="56" r={radius} fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="12" />
      <circle cx="56" cy="56" r={radius} fill="none" stroke={color} strokeWidth="12" strokeLinecap="round"
              strokeDasharray={`${(pct / 100) * circumference} ${circumference}`}
              transform="rotate(-90 56 56)" style={{ transition: 'stroke-dasharray 420ms cubic-bezier(.22,1,.36,1)' }} />
      <text x="56" y="61" textAnchor="middle" fontSize="20" fontWeight="700" fill="#F4F7FC">{pct}%</text>
    </svg>
    <div><div style={{ fontWeight: 650 }}>{label}</div><div className="dim tiny">{value.toLocaleString('en-IN')} of {total.toLocaleString('en-IN')}</div></div>
  </div>;
}
