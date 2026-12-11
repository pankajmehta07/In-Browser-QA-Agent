import React from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import './collection-pagination.css';

export function CollectionPager({ page, kind }) {
  if (page.legacy) return null;
  return <nav className="collection-pagination" aria-label={kind + ' pages'}>
    <span role="status">{page.loading ? 'Loading...' : page.filteredTotal + ' matching ' + (kind === 'test' ? 'tests' : 'runs')}</span>
    <div>
      <button className="secondary-button icon-only" type="button" aria-label={'Previous ' + kind + ' page'} title="Previous page" disabled={page.loading || !page.hasPrevious} onClick={page.previous}><ChevronLeft size={17} /></button>
      <button className="secondary-button icon-only" type="button" aria-label={'Next ' + kind + ' page'} title="Next page" disabled={page.loading || !page.nextCursor} onClick={page.next}><ChevronRight size={17} /></button>
    </div>
    {page.error && <p role="alert">{page.error}</p>}
  </nav>;
}
