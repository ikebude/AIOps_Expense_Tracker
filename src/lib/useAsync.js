import { useCallback, useEffect, useRef, useState } from 'react'

// Load data when `key` changes; `reload()` loads again. setState only happens after the promise
// settles, never synchronously inside the effect.
export function useAsync(fn, key = '') {
  const fnRef = useRef(fn)
  const [state, setState] = useState({ status: 'loading', data: null, error: '' })
  const [tick, setTick] = useState(0)
  const reload = useCallback(() => setTick((t) => t + 1), [])

  useEffect(() => {
    fnRef.current = fn
  })

  useEffect(() => {
    let alive = true
    Promise.resolve()
      .then(() => fnRef.current())
      .then((data) => alive && setState({ status: 'ready', data, error: '' }))
      .catch((e) => alive && setState({ status: 'error', data: null, error: e?.message || 'Something went wrong' }))
    return () => {
      alive = false
    }
  }, [key, tick])

  return { ...state, reload }
}
