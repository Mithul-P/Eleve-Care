import { describe, expect, it } from 'vitest'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { ThemeToggle, readTheme } from '../theme'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

describe('theme toggle', () => {
  it('defaults to dark and switches to light and back, remembering the choice', async () => {
    localStorage.removeItem('elevcare.theme')
    expect(readTheme()).toBe('dark')
    const div = document.createElement('div'); document.body.appendChild(div)
    const root = createRoot(div)
    await act(async () => root.render(<ThemeToggle />))
    expect(document.documentElement.dataset.theme).toBe('dark')
    await act(async () => div.querySelector('button').click())
    expect(document.documentElement.dataset.theme).toBe('light')
    expect(localStorage.getItem('elevcare.theme')).toBe('light')
    await act(async () => div.querySelector('button').click())
    expect(document.documentElement.dataset.theme).toBe('dark')
    await act(async () => root.unmount())
  })
})
