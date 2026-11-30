// Fleet as a live graph: each elevator is a hub, its four suspension components are leaves
// coloured by status, and sensor packets travel the edges. The layout settles once, then holds
// still; it only moves again while a node is dragged.
import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'

const LEVEL = { critical: 'bad', high: 'bad', 'at-risk': 'bad', medium: 'warn', good: 'good' }
const LABEL = { bad: 'At risk', warn: 'Watch', good: 'Good' }
const VAR = { bad: '--critical', warn: '--warning', good: '--good' }

function readColors(el) {
  const probe = document.createElement('i')
  probe.style.display = 'none'
  el.appendChild(probe)
  const get = (v) => { probe.style.color = `var(${v})`; return getComputedStyle(probe).color }
  const c = { bad: get(VAR.bad), warn: get(VAR.warn), good: get(VAR.good), ink: get('--text-primary'), muted: get('--text-muted'), bg: get('--bg') }
  probe.remove()
  return c
}

function leavesFor(e) {
  const n = e.component_counts || {}
  const out = []
  for (const k of ['at-risk', 'medium', 'good']) for (let i = 0; i < (n[k] || 0); i++) out.push(LEVEL[k])
  while (out.length < 4) out.push('good')
  return out.slice(0, 6)
}

export default function FleetGraph({ elevators }) {
  const wrap = useRef(null)
  const canvas = useRef(null)
  const tip = useRef(null)
  const navigate = useNavigate()

  useEffect(() => {
    const fig = wrap.current, cv = canvas.current, tipEl = tip.current
    if (!fig || !cv || !cv.getContext) return
    const ctx = cv.getContext('2d')
    if (!ctx) return
    const rm = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    let W = 0, H = 0, N = [], E = [], packets = [], alpha = 1, drag = null, hover = null, raf = 0, colors = readColors(fig)

    const build = () => {
      N = []; E = []
      const narrow = W < 560, spoke = narrow ? 38 : 60
      const hubs = []
      elevators.forEach((e, i) => {
        const a = (i / elevators.length) * Math.PI * 2 - Math.PI / 2
        const s = LEVEL[e.risk?.worst] || LEVEL[e.status] || 'good'
        const hub = { x: W / 2 + Math.cos(a) * W * (narrow ? 0.3 : 0.28), y: (H - 24) / 2 + Math.sin(a) * H * (narrow ? 0.3 : 0.28), pin: narrow, vx: 0, vy: 0, r: 14, hub: true, e, s,
          title: e.name, text: `Health ${Math.round(e.health_score ?? 0)} · ${LABEL[s]}` }
        N.push(hub); hubs.push(hub)
        leavesFor(e).forEach((ls, j, arr) => {
          const b = a + (j - (arr.length - 1) / 2) * 0.55
          const worst = j === 0 && ls !== 'good' && e.worst_component
          const leaf = { x: hub.x + Math.cos(b) * spoke, y: hub.y + Math.sin(b) * spoke, vx: 0, vy: 0, r: 6.5, s: ls, e,
            title: worst ? `${e.name} / ${e.worst_component.name}` : e.name,
            text: worst ? `Health ${Math.round(e.worst_component.health_score ?? 0)} · ${LABEL[ls]}` : `Component · ${LABEL[ls]}` }
          N.push(leaf); E.push([hub, leaf, spoke])
        })
      })
      hubs.forEach((h, i) => hubs.length > 1 && E.push([h, hubs[(i + 1) % hubs.length], Math.min(W, H) * 0.36]))
    }

    const step = () => {
      if (alpha < 0.003 && !drag) return
      const A = alpha, charge = Math.min(1, (Math.min(W, H) / 420) ** 2)
      for (const n of N) { n.vx += (W / 2 - n.x) * 0.0006 * A; n.vy += (H / 2 - n.y) * 0.0008 * A }
      for (let i = 0; i < N.length; i++) for (let j = i + 1; j < N.length; j++) {
        const a = N[i], b = N[j]
        let dx = b.x - a.x, dy = b.y - a.y
        const d2 = dx * dx + dy * dy + 0.01
        if (d2 > 40000) continue
        const f = ((a.hub && b.hub ? 900 : 220) * A * charge) / d2
        dx *= f; dy *= f; a.vx -= dx; a.vy -= dy; b.vx += dx; b.vy += dy
      }
      for (const [a, b, L] of E) {
        const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1, f = (d - L) * 0.012 * A
        a.vx += (dx / d) * f; a.vy += (dy / d) * f; b.vx -= (dx / d) * f; b.vy -= (dy / d) * f
      }
      for (const n of N) {
        if (n === drag || (n.pin && !drag)) { n.vx = n.vy = 0; continue }
        n.vx *= 0.6; n.vy *= 0.6
        n.x = Math.max(n.r + 4, Math.min(W - n.r - 4, n.x + n.vx))
        n.y = Math.max(n.r + 22, Math.min(H - (W < 560 ? 58 : 34), n.y + n.vy))
      }
      alpha *= 0.985
    }

    const draw = (t) => {
      ctx.clearRect(0, 0, W, H)
      ctx.lineWidth = 1
      for (const [a, b] of E) {
        const ring = a.hub && b.hub
        ctx.strokeStyle = colors.muted; ctx.globalAlpha = ring ? 0.3 : 0.5
        ctx.setLineDash(ring ? [3, 4] : [])
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke()
      }
      ctx.setLineDash([]); ctx.globalAlpha = 1
      if (!rm && Math.random() < 0.16) {
        const leaves = E.filter(([a, b]) => !(a.hub && b.hub))
        const k = leaves[(Math.random() * leaves.length) | 0]
        if (k) packets.push({ a: k[1], b: k[0], p: 0, s: k[1].s })
      }
      packets = packets.filter((p) => (p.p += 0.022) < 1)
      for (const p of packets) {
        ctx.fillStyle = colors[p.s]
        ctx.beginPath(); ctx.arc(p.a.x + (p.b.x - p.a.x) * p.p, p.a.y + (p.b.y - p.a.y) * p.p, 2.3, 0, 7); ctx.fill()
      }
      for (const n of N) {
        const c = colors[n.s]
        if (n.hub && n.s === 'bad' && !rm) {
          const k = (t / 1000) % 1
          ctx.strokeStyle = c; ctx.globalAlpha = 1 - k; ctx.lineWidth = 2
          ctx.beginPath(); ctx.arc(n.x, n.y, n.r + 4 + k * 16, 0, 7); ctx.stroke(); ctx.globalAlpha = 1
        }
        ctx.fillStyle = n.hub ? colors.bg : c
        ctx.strokeStyle = n.hub ? c : colors.bg
        ctx.lineWidth = n.hub ? 3 : 2
        ctx.beginPath(); ctx.arc(n.x, n.y, n === hover ? n.r + 3 : n.r, 0, 7); ctx.fill(); ctx.stroke()
      }
      for (const n of N) {
        if (n.hub) {
          const label = n.e.name.replace(/\s*\(Demo\)/, '')
          ctx.font = '500 12px "Geist Mono", ui-monospace, monospace'; ctx.textAlign = 'center'
          const half = ctx.measureText(label).width / 2
          const lx = Math.max(half + 4, Math.min(W - half - 4, n.x))
          ctx.lineWidth = 4; ctx.strokeStyle = colors.bg; ctx.strokeText(label, lx, n.y - n.r - 9)
          ctx.fillStyle = colors.ink; ctx.fillText(label, lx, n.y - n.r - 9)
        }
      }
    }

    const loop = (t) => { step(); draw(t); raf = requestAnimationFrame(loop) }

    const resize = () => {
      const r = fig.getBoundingClientRect(), dpr = window.devicePixelRatio || 1
      const w0 = W
      W = r.width; H = r.height
      if (!W || !H) return
      cv.width = W * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      if (!N.length || Math.abs(w0 - W) > 40) {
        build(); alpha = 1
        for (let i = 0; i < 500; i++) step()
        alpha = 0.05
      }
    }

    const at = (ev) => {
      const r = cv.getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top
      return [x, y, N.find((n) => Math.hypot(n.x - x, n.y - y) < n.r + 6)]
    }
    let moved = false
    const down = (ev) => { const [, , n] = at(ev); if (n) { drag = n; moved = false; cv.setPointerCapture?.(ev.pointerId) } }
    const move = (ev) => {
      const [x, y, n] = at(ev)
      if (drag) { drag.x = x; drag.y = y; drag.vx = drag.vy = 0; alpha = Math.max(alpha, 0.25); moved = true }
      hover = n
      cv.style.cursor = n ? (n.hub ? 'pointer' : 'grab') : 'default'
      if (n && tipEl) {
        tipEl.replaceChildren()
        const b = document.createElement('b'); b.textContent = n.title
        const d = document.createElement('div'); d.textContent = n.text + (n.hub ? ' · click to open' : '')
        tipEl.append(b, d)
        tipEl.style.left = `${Math.min(x + 14, W - 250)}px`; tipEl.style.top = `${Math.max(y - 56, 4)}px`; tipEl.style.opacity = 1
      } else if (tipEl) tipEl.style.opacity = 0
    }
    const up = (ev) => {
      const [, , n] = at(ev)
      if (n && n === drag && !moved) navigate(`/elevators/${n.e.id}`)
      drag = null
    }
    const leave = () => { hover = null; if (tipEl) tipEl.style.opacity = 0 }
    const retheme = () => { colors = readColors(fig) }

    cv.addEventListener('pointerdown', down); cv.addEventListener('pointermove', move)
    cv.addEventListener('pointerup', up); cv.addEventListener('pointerleave', leave)
    window.addEventListener('elevcare:theme', retheme)
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(resize) : null
    ro?.observe(fig)
    resize()
    raf = requestAnimationFrame(loop)
    return () => {
      cancelAnimationFrame(raf); ro?.disconnect()
      cv.removeEventListener('pointerdown', down); cv.removeEventListener('pointermove', move)
      cv.removeEventListener('pointerup', up); cv.removeEventListener('pointerleave', leave)
      window.removeEventListener('elevcare:theme', retheme)
    }
  }, [elevators, navigate])

  return (
    <div className="frame graph-fig" ref={wrap}>
      <canvas ref={canvas} aria-label="Fleet graph: elevators and their components coloured by status" role="img" />
      <div className="graph-tip" ref={tip} style={{ opacity: 0 }} />
      <div className="graph-legend">
        <span><span className="dot" style={{ background: 'var(--good)', marginRight: 6 }} />Good</span>
        <span><span className="dot" style={{ background: 'var(--warning)', marginRight: 6 }} />Watch</span>
        <span><span className="dot" style={{ background: 'var(--critical)', marginRight: 6 }} />At risk</span>
        <span>Drag a node · click a lift to open it</span>
      </div>
    </div>
  )
}
