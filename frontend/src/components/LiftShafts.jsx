// One shaft per lift: the car travels between floors with acceleration and braking, doors open at
// each stop, and a floor indicator shows the floor and direction. Floors and speed come from the
// elevator record; the car position itself is simulated until the backend streams it.
import { useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'

const FLOOR_M = 3.2 // metres per floor
const TIME_SCALE = 2.4 // run the cars a little faster than life so the view stays lively
const floorLabel = (f) => (f < 0.5 ? 'G' : String(Math.round(f)).padStart(2, '0'))

export default function LiftShafts({ elevators }) {
  const root = useRef(null)

  useEffect(() => {
    const el = root.current
    if (!el) return
    const rm = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    let seed = 7
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647
    const cars = elevators.map((e) => {
      const node = el.querySelector(`[data-id="${CSS.escape(e.id)}"]`)
      if (!node) return null
      const F = Math.max(2, e.floors || 10)
      const f = Math.floor(rnd() * F)
      return {
        e, F, mps: e.speed_mps || 1, f, tgt: f, v: 0, dwell: 0.5 + rnd() * 3, last: '',
        demo: !!e.is_demo && ['critical', 'high'].includes(e.risk?.worst),
        car: node.querySelector('.shaft-car'), cable: node.querySelector('.shaft-cable'), well: node.querySelector('.shaft-well'),
        num: node.querySelector('.shaft-ind b'), dir: node.querySelector('.shaft-dir'), msg: node.querySelector('.shaft-msg'),
      }
    }).filter(Boolean)

    let prev = 0, raf = 0
    const tick = (t) => {
      const dt = Math.min(0.05, (t - (prev || t)) / 1000)
      prev = t
      for (const c of cars) {
        const vmax = (c.mps / FLOOR_M) * TIME_SCALE, acc = vmax * 1.1
        if (c.dwell > 0) {
          c.dwell -= dt
          c.car.classList.toggle('open', c.dwell > 0.6)
          if (c.dwell <= 0) {
            let n
            do { n = rnd() < 0.3 ? 0 : Math.floor(rnd() * c.F) } while (n === Math.round(c.f))
            c.tgt = n
          }
        } else {
          const sgn = Math.sign(c.tgt - c.f), dist = Math.abs(c.tgt - c.f)
          if (rm) c.f = c.tgt
          else {
            c.v = dist <= (c.v * c.v) / (2 * acc) + 0.002 ? Math.max(c.v - acc * dt, 0.12) : Math.min(c.v + acc * dt, vmax)
            c.f += sgn * c.v * dt
          }
          if (rm || Math.abs(c.tgt - c.f) < 0.01 || Math.sign(c.tgt - c.f) !== sgn) { c.f = c.tgt; c.v = 0; c.dwell = 1.6 + rnd() * 2.6 }
        }
        const H = c.well.clientHeight, ch = c.car.offsetHeight, y = (c.f / (c.F - 1)) * (H - ch)
        const moving = c.dwell <= 0, up = c.tgt > c.f
        // the demo lift's complaint: sway between floors 8 and 10
        const sway = c.demo && moving && c.f > 7.5 && c.f < 10.5
        const x = sway && !rm ? Math.sin(t / 55) * 2.2 : 0
        c.car.style.transform = `translate(${x}px, ${-y}px)`
        c.cable.style.height = `${Math.max(0, H - y - ch)}px`
        const lab = floorLabel(c.f)
        if (c.num.textContent !== lab) c.num.textContent = lab
        c.dir.className = `shaft-dir${moving ? (up ? '' : ' down') : ' idle'}`
        const text = sway ? 'Rope sway, floors 8 to 10' : moving ? `Going ${up ? 'up' : 'down'} to ${floorLabel(c.tgt)} · ${c.mps} m/s` : `Doors open at ${floorLabel(c.f)}`
        if (text !== c.last) { c.msg.textContent = text; c.msg.classList.toggle('alarm', sway); c.last = text }
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [elevators])

  return (
    <>
      <div className="shafts-head">
        <h2>Where each lift is now</h2>
        <span className="small muted">Car position simulated from each lift's floors and speed</span>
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
            <div className="shaft-msg">Doors open at G</div>
          </Link>
        ))}
      </div>
    </>
  )
}
