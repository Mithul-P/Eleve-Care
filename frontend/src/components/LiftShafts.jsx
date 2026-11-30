// One shaft per lift, driven by the backend's live car-motion model: the server sends a
// `lift_motion` event whenever a car departs, arrives or closes its doors, and this view
// interpolates the car between events with the same speed profile (accelerate, cruise,
// brake), so the animation is smooth without streaming positions every frame.
// Lifts are busy at their building's peak hours and mostly parked at night.
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { useLive } from '../live'

const floorLabel = (f) => (f < 0.5 ? 'G' : String(Math.round(f)).padStart(2, '0'))

// Distance covered t seconds into a run (mirrors backend lift_motion.run_position_m).
function runPosition(t, dist, vmax, acc) {
  if (t <= 0 || dist <= 0) return 0
  const v = Math.min(vmax, Math.sqrt(dist * acc))
  const ta = v / acc
  const total = dist >= (vmax * vmax) / acc ? dist / vmax + vmax / acc : 2 * Math.sqrt(dist / acc)
  if (t >= total) return dist
  if (t < ta) return 0.5 * acc * t * t
  if (t > total - ta) { const r = total - t; return dist - 0.5 * acc * r * r }
  return 0.5 * acc * ta * ta + v * (t - ta)
}

const now = () => performance.now() / 1000

function toPlan(m) {
  return { ...m, t0: now() - (m.elapsed_s || 0) }
}

export default function LiftShafts({ elevators }) {
  const root = useRef(null)
  const plans = useRef({})
  const [live, setLive] = useState(null) // null = loading, true/false = backend streams motion
  const { subscribe } = useLive() || {}

  // Initial positions, refreshed on reconnect and every minute to stay in step.
  useEffect(() => {
    let alive = true
    const load = () => api('/elevators/motion').then((r) => {
      if (!alive) return
      r.lifts.forEach((m) => { plans.current[m.elevator_id] = toPlan(m) })
      setLive(r.live)
    }).catch(() => alive && setLive(false))
    load()
    const t = setInterval(load, 60000)
    const off = subscribe?.((msg) => {
      if (msg.type === 'lift_motion' && msg.data) plans.current[msg.data.elevator_id] = toPlan(msg.data)
      else if (msg.type === 'hello') load()
    })
    return () => { alive = false; clearInterval(t); off?.() }
  }, [subscribe])

  useEffect(() => {
    const el = root.current
    if (!el) return
    const rm = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    const cars = elevators.map((e) => {
      const node = el.querySelector(`[data-id="${CSS.escape(e.id)}"]`)
      if (!node) return null
      return {
        e, F: Math.max(2, e.floors || 10), last: '', lastDir: '',
        demo: !!e.is_demo && ['critical', 'high'].includes(e.risk?.worst),
        car: node.querySelector('.shaft-car'), cable: node.querySelector('.shaft-cable'), well: node.querySelector('.shaft-well'),
        num: node.querySelector('.shaft-ind b'), dir: node.querySelector('.shaft-dir'), msg: node.querySelector('.shaft-msg'),
      }
    }).filter(Boolean)

    let raf = 0
    const tick = (t) => {
      const n = now()
      for (const c of cars) {
        const p = plans.current[c.e.id]
        let f = 0, moving = false, up = true, open = false, text
        if (!p) {
          text = live === false ? 'No live position' : 'Connecting…'
        } else {
          const el = n - p.t0
          const fh = p.floor_height_m || 3.2
          if (p.state === 'moving') {
            const dist = Math.abs(p.target - p.floor) * fh
            const s = rm ? dist : runPosition(el, dist, p.speed_mps, p.accel_mps2 || 0.8)
            f = p.floor + Math.sign(p.target - p.floor) * (s / fh)
            moving = s < dist
            up = p.target > p.floor
            text = moving ? `Going ${up ? 'up' : 'down'} to ${floorLabel(p.target)} · ${Math.round(p.load_pct || 0)}% full` : `Arriving at ${floorLabel(p.target)}`
          } else {
            f = p.floor
            open = p.state === 'doors' && el > 0.2 && el < (p.duration_s || 8) - 2.4
            text = p.state === 'doors' ? `Doors open at ${floorLabel(f)}` : `Parked at ${floorLabel(f)}`
          }
        }
        const H = c.well.clientHeight, ch = c.car.offsetHeight
        const y = (Math.max(0, Math.min(c.F - 1, f)) / (c.F - 1)) * (H - ch)
        // the demo lift's complaint: sway between floors 8 and 10
        const sway = c.demo && moving && f > 7.5 && f < 10.5
        const x = sway && !rm ? Math.sin(t / 55) * 2.2 : 0
        c.car.style.transform = `translate(${x}px, ${-y}px)`
        c.cable.style.height = `${Math.max(0, H - y - ch)}px`
        c.car.classList.toggle('open', open)
        const lab = floorLabel(f)
        if (c.num.textContent !== lab) c.num.textContent = lab
        const dir = `shaft-dir${moving ? (up ? '' : ' down') : ' idle'}`
        if (dir !== c.lastDir) { c.dir.className = dir; c.lastDir = dir }
        if (sway) text = 'Rope sway, floors 8 to 10'
        if (text !== c.last) { c.msg.textContent = text; c.msg.classList.toggle('alarm', sway); c.last = text }
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [elevators, live])

  return (
    <>
      <div className="shafts-head">
        <h2>Where each lift is now</h2>
        <span className="small muted">Live car position · busiest at each building's peak hours (IST)</span>
      </div>
      <div className="shafts" ref={root}>
        {elevators.map((e) => (
          <Link key={e.id} to={`/elevators/${e.id}`} className={`shaft risk-${e.risk?.worst || 'good'}`} data-id={e.id} title={e.name}>
            <div className="shaft-ind"><b>G</b><span className="shaft-dir idle">▲</span></div>
            <div className="shaft-well" style={{ '--f': Math.max(2, e.floors || 10) }}>
              <span className="shaft-cable" />
              <div className="shaft-car"><i className="shaft-door" /><i className="shaft-door" /></div>
            </div>
            <div className="shaft-name">
              <span className="lg">{e.name.replace(/\s*\(Demo\)/, '').replace(' - Lift ', ' · L')}</span>
              <span className="sm">{e.name.replace(/\s*\(Demo\)/, '').replace(/^Tower /, '').replace(' - Lift ', ' · L').replace(/ Lift$/, '')}</span>
            </div>
            <div className="shaft-msg">Connecting…</div>
          </Link>
        ))}
      </div>
    </>
  )
}
