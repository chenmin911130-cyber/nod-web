import { useLayoutEffect, useRef, useState } from 'react'
import { dayLabel } from './adminModel'
import { Icon } from './AdminIcons'

type Point = { day: string; value: number; missing?: boolean; flag?: boolean; caption: string }
type ChartProps = {
  points: Point[]; selected: string; select: (day: string) => void; label: string
  format: (n: number) => string; axis: (n: number) => string
}
function ticksFor(max: number) {
  if (max <= 0) return [0, 1]
  const raw = max / 3, power = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map(x => x * power).find(x => x >= raw * .999)!
  return Array.from({ length: Math.ceil(max / step - .001) + 1 }, (_, i) => +(i * step).toPrecision(6))
}

export function Chart({ points, selected, select, label, format, axis }: ChartProps) {
  const plot = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(300)
  const [hover, setHover] = useState(-1)
  useLayoutEffect(() => {
    const el = plot.current!
    const measure = () => setWidth(Math.max(200, el.clientWidth))
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    measure()
    return () => observer.disconnect()
  }, [])
  const count = points.length
  const index = Math.max(0, points.findIndex(p => p.day === selected))
  const current = points[index], tip = points[hover]
  const ticks = ticksFor(Math.max(...points.map(p => p.value)))
  const inner = width - Math.max(...ticks.map(t => axis(t).length)) * 6.6 - 10
  const height = 170, step = inner / count, bar = Math.max(1, Math.min(22, step * .68))
  const y = (v: number) => height - (height - 14) * v / ticks[ticks.length - 1]
  const cx = (i: number) => step * (i + .5)
  const clamp = (i: number) => Math.max(0, Math.min(count - 1, i))
  const at = (x: number) => clamp(Math.floor((x - plot.current!.getBoundingClientRect().left) / step))
  const pick = (i: number) => select(points[clamp(i)].day)
  const text = (p: Point) => p.missing ? 'No record' : format(p.value)
  const keys: Record<string, number> = { ArrowUp: index + 1, ArrowRight: index + 1, ArrowLeft: index - 1,
    ArrowDown: index - 1, Home: 0, End: count - 1 }
  const labelCount = Math.min(count, count <= 7 && inner >= count * 48 ? count : inner < 230 ? 3 : 4)
  const labels = Array.from({ length: labelCount }, (_, i) => Math.round(i * (count - 1) / Math.max(1, labelCount - 1)))
  return <>
    <div className="chart-h"><div aria-live="polite"><b>{text(current)}</b><span>{current.caption}</span></div>
      <div className="steps">
        <button className="icon-btn" aria-label="Previous day" disabled={index === 0} onClick={() => pick(index - 1)}><Icon name="left"/></button>
        <button className="icon-btn" aria-label="Next day" disabled={index === count - 1} onClick={() => pick(index + 1)}><Icon name="right"/></button>
      </div></div>
    <div className="plot" ref={plot} tabIndex={0} role="slider" aria-label={label} aria-valuemin={0} aria-valuemax={count - 1}
      aria-valuenow={index} aria-valuetext={`${dayLabel(current.day, true)}, ${text(current)}${current.flag ? ', limit reached' : ''}`}
      onClick={e => pick(at(e.clientX))} onPointerLeave={() => setHover(-1)}
      onPointerMove={e => { if (e.pointerType === 'mouse') setHover(at(e.clientX)) }}
      onKeyDown={e => { if (typeof keys[e.key] === 'number') { e.preventDefault(); pick(keys[e.key]) } }}>
      <svg height={height + 26} viewBox={`0 0 ${width} ${height + 26}`} aria-hidden="true">
        {ticks.map(t => <g key={t}><line className="gl" x1={0} x2={inner} y1={y(t)} y2={y(t)}/>
          <text x={width} y={y(t) + 4} textAnchor="end">{axis(t)}</text></g>)}
        {points.map((p, i) => {
          const state = i === index ? ' sel' : i === hover ? ' hov' : ''
          if (p.missing) return <circle key={p.day} className={'miss' + state} cx={cx(i)} cy={height - 6} r={Math.min(3, step * .3)}/>
          if (!p.value) return null
          const h = Math.max(2, height - y(p.value)), r = Math.min(4, bar / 2, h)
          return <g key={p.day}><path className={'b' + state}
            d={`M${cx(i) - bar / 2} ${height}V${height - h + r}q0 -${r} ${r} -${r}h${bar - 2*r}q${r} 0 ${r} ${r}V${height}z`}/>
            {p.flag && <path d={`M${cx(i)} ${y(p.value) - 5}l-4.5 -7h9z`} fill="var(--rec)"/>}</g>
        })}
        {labels.map(i => <text key={i} x={i === 0 ? 0 : i === count - 1 ? inner : cx(i)} y={height + 20}
          textAnchor={i === 0 ? 'start' : i === count - 1 ? 'end' : 'middle'}>{dayLabel(points[i].day)}</text>)}
      </svg>
      {tip && <div className="tip" style={{ left: Math.max(90, Math.min(width - 90, cx(hover))), top: tip.missing ? height - 20 : y(tip.value) - 8 }}>
        <b>{text(tip)}</b>{dayLabel(tip.day, true)}{tip.flag && ' · limit reached'}</div>}
    </div>
  </>
}
