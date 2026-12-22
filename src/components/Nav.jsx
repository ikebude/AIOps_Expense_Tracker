import { PAGES } from '../lib/pages'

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
