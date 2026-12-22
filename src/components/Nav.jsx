export const PAGES = [
  { id: 'overview', label: 'Overview' },
  { id: 'import', label: 'Import' },
  { id: 'budgets', label: 'Budgets' },
  { id: 'income', label: 'Income' },
  { id: 'rules', label: 'Rules' },
  { id: 'settings', label: 'Settings' },
]

export function pageFromHash(hash) {
  const id = (hash || '').replace(/^#\//, '')
  return PAGES.some((p) => p.id === id) ? id : 'overview'
}

export default function Nav({ page, onPage }) {
  return (
    <nav className="nav" aria-label="Main">
      <ul>
        {PAGES.map((p) => (
          <li key={p.id}>
            <a
              href={`#/${p.id}`}
              aria-current={page === p.id ? 'page' : undefined}
              onClick={(e) => {
                e.preventDefault()
                onPage(p.id)
              }}
            >
              {p.label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  )
}
