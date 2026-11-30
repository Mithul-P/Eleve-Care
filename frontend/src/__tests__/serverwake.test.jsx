import { describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot } from 'react-dom/client'

let healthy = false
vi.mock('../api', () => ({ api: vi.fn(async () => { if (!healthy) throw new Error('asleep'); return { status: 'ok' } }) }))
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const { default: ServerWake } = await import('../components/ServerWake')

describe('server wake screen', () => {
  it('shows the waking screen while the API sleeps, then the app once /health answers', async () => {
    vi.useFakeTimers()
    const div = document.createElement('div'); document.body.appendChild(div)
    const root = createRoot(div)
    await act(async () => root.render(<ServerWake><p>app ready</p></ServerWake>))
    await act(async () => { vi.advanceTimersByTime(2600) })
    expect(div.textContent).toContain('Waking the demo server')
    healthy = true
    await act(async () => { vi.advanceTimersByTime(3100) })
    expect(div.textContent).toContain('app ready')
    await act(async () => root.unmount())
    vi.useRealTimers()
  })
})
