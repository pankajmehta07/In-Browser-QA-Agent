import { useCallback, useEffect, useRef, useState } from 'react';
import { apiRequest } from './api.js';

export function usePagedCollection(path, filters = {}) {
  const query = JSON.stringify(filters);
  const [position, setPosition] = useState({ query, cursor: '', previous: [] });
  const [page, setPage] = useState({ items: [], total: 0, filteredTotal: 0, categories: [], nextCursor: null, legacy: true });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const generation = useRef(0), request = useRef(null), initial = useRef(true);
  const cursor = position.query === query ? position.cursor : '';
  const previous = position.query === query ? position.previous : [];
  const reload = useCallback(async () => {
    const token = ++generation.current;
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true); setError('');
    try {
      const values = JSON.parse(query), parameters = new URLSearchParams({ pageSize: '30' });
      if (cursor) parameters.set('cursor', cursor);
      if (values.search) parameters.set('q', values.search.trim());
      if (values.status && values.status !== 'all') parameters.set('status', values.status);
      if (values.category && values.category !== 'all') parameters.set('category', values.category);
      const body = await apiRequest(path + '?' + parameters, { signal: controller.signal });
      if (token !== generation.current || controller.signal.aborted) return null;
      if (Array.isArray(body)) {
        setPage({ items: body, total: body.length, filteredTotal: body.length, categories: [], nextCursor: null, legacy: true });
      } else {
        if (!body || !Array.isArray(body.items) || !Number.isFinite(body.total)) throw new Error('The collection response is invalid.');
        setPage({ ...body, categories: body.categories || [], legacy: false });
      }
      return body;
    } catch (failure) {
      if (token !== generation.current || controller.signal.aborted) return null;
      setError(failure.message);
      throw failure;
    } finally {
      if (token === generation.current) setLoading(false);
    }
  }, [path, query, cursor]);
  useEffect(() => {
    if (initial.current) { initial.current = false; return undefined; }
    generation.current += 1;
    request.current?.abort();
    setLoading(true);
    const timer = setTimeout(() => { reload().catch(() => {}); }, 200);
    return () => clearTimeout(timer);
  }, [reload]);
  useEffect(() => () => { generation.current += 1; request.current?.abort(); }, []);
  return { ...page, loading, error, reload, hasPrevious: previous.length > 0,
    next: () => { if (page.nextCursor && !loading) setPosition({ query, cursor: page.nextCursor, previous: [...previous, cursor] }); },
    previous: () => { if (previous.length && !loading) setPosition({ query, cursor: previous.at(-1), previous: previous.slice(0, -1) }); } };
}
