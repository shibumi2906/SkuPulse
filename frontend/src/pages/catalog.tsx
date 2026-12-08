import { useEffect, useState, type FormEvent } from 'react'
import { api, type Account, type CatalogPage } from '@/api/client'
import { EmptyNotice, ErrorNotice, Loading } from '@/components/feedback'
import { Button } from '@/components/ui/button'

const PAGE_SIZE = 20

export function Catalog() {
  const [accounts, setAccounts] = useState<Account[]>([])
  const [account, setAccount] = useState('')
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [data, setData] = useState<CatalogPage | null>(null)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState<unknown>(null)
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    void api.accounts(controller.signal)
      .then(setAccounts)
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure)
      })
    return () => controller.abort()
  }, [revision])

  useEffect(() => {
    const controller = new AbortController()
    setBusy(true)
    setError(null)
    void api.catalog({ account, search, limit: PAGE_SIZE, offset }, controller.signal)
      .then(setData)
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure)
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false)
      })
    return () => controller.abort()
  }, [account, search, offset, revision])

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setAccount(String(form.get('account') ?? ''))
    setSearch(String(form.get('search') ?? '').trim())
    setOffset(0)
  }

  return (
    <>
      <div className="page-heading"><h1>Catalog</h1></div>
      <form className="panel filters" onSubmit={filter}>
        <label>Account
          <select name="account" defaultValue=""><option value="">All accounts</option>
            {accounts.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </label>
        <label>Search SKU or title<input name="search" type="search" maxLength={120} /></label>
        <Button type="submit" disabled={busy}>Search</Button>
      </form>
      {busy && <Loading label="Loading catalog…" />}
      {error !== null && <div className="panel"><ErrorNotice error={error} />
        <Button variant="outline" onClick={() => setRevision((value) => value + 1)}>Retry</Button>
      </div>}
      {data && <section className="panel" aria-label="Listings">
        {data.items.length === 0
          ? <EmptyNotice message="No listings match these filters." />
          : <div className="table-scroll" tabIndex={0} role="region" aria-label="Catalog table">
            <table>
              <thead><tr><th>SKU</th><th>Title</th><th>Account</th><th>Warehouse</th>
                <th>Priority</th><th>Status</th></tr></thead>
              <tbody>{data.items.map((item) => <tr key={item.listing_id}>
                <td><strong>{item.sku}</strong></td><td>{item.title}</td><td>{item.account.name}</td>
                <td>{item.warehouse}</td><td>{item.priority ? 'High' : 'Standard'}</td>
                <td>{item.active ? 'Active' : 'Inactive'}</td>
              </tr>)}</tbody>
            </table>
          </div>}
        <div className="pagination">
          <span>{data.total} {data.total === 1 ? 'listing' : 'listings'}</span>
          <Button variant="outline" disabled={busy || offset === 0}
            onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</Button>
          <Button variant="outline" disabled={busy || offset + PAGE_SIZE >= data.total}
            onClick={() => setOffset(offset + PAGE_SIZE)}>Next</Button>
        </div>
      </section>}
    </>
  )
}

