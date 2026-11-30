// The API sleeps when nobody is using it (Render free plan) and re-seeds the demo fleet when it
// wakes. On first load we ping /health; if it is slow, show a waking screen until it answers.
import { useEffect, useState } from 'react'
import { api } from '../api'
import { Logo } from '../icons'

export default function ServerWake({ children }) {
  const [state, setState] = useState('checking') // checking | waking | ready
  const [secs, setSecs] = useState(0)

  useEffect(() => {
    let alive = true, timer = 0
    const slow = setTimeout(() => alive && setState((s) => (s === 'ready' ? s : 'waking')), 2500)
    const tick = setInterval(() => alive && setSecs((s) => s + 1), 1000)
    const ping = async () => {
      try {
        const h = await api('/health', { auth: false })
        if (alive && h?.status) { setState('ready'); clearInterval(tick); return }
      } catch { /* still asleep */ }
      if (alive) timer = setTimeout(ping, 3000)
    }
    ping()
    return () => { alive = false; clearTimeout(slow); clearTimeout(timer); clearInterval(tick) }
  }, [])

  if (state === 'ready') return children
  if (state === 'checking') return null
  return (
    <div className="center-page">
      <div className="card auth-card wake-card" role="status" aria-live="polite">
        <div className="brand">
          <Logo className="brand-mark" />
          <div><div className="brand-name">Elev Care</div><div className="brand-sub">Predictive reliability for elevator suspension systems</div></div>
        </div>
        <h2>Waking the demo server</h2>
        <p className="secondary">The server sleeps when nobody is using it. It is starting up and loading a fresh demo fleet with 60 days of history. This usually takes under a minute.</p>
        <div className="wake-bar"><span /></div>
        <p className="note mono">{secs}s</p>
      </div>
    </div>
  )
}
