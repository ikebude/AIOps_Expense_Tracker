export const PAGES = [
  { id: 'overview', label: 'Overview' },
  { id: 'import', label: 'Import' },
  { id: 'budgets', label: 'Budgets' },
  { id: 'income', label: 'Income' },
  { id: 'insights', label: 'Repeats and tax' },
  { id: 'rules', label: 'Rules' },
  { id: 'billing', label: 'Billing' },
  { id: 'settings', label: 'Settings' },
]

export function pageFromHash(hash) {
  const id = (hash || '').replace(/^#\//, '')
  return PAGES.some((p) => p.id === id) ? id : 'overview'
}
