import base64
import hashlib
import json
from datetime import datetime


def _fingerprint(team, kind, search, status, category):
    return hashlib.sha256(json.dumps([team, kind, search, status, category]).encode()).hexdigest()


async def page_records(pool, team, kind, *, limit=30, cursor='', search='', status='', category=''):
    if kind not in {'test', 'run'} or not 1 <= limit <= 100 or len(search) > 300 or len(category) > 200 or status not in {'', 'all', 'passed', 'failed', 'flaky', 'healed', 'blocked', 'cancelled'}:
        raise ValueError('Invalid collection paging options.')
    fingerprint = _fingerprint(team, kind, search, status, category)
    after, identity = None, ''
    if cursor:
        try:
            if len(cursor) > 4096:
                raise ValueError()
            value = json.loads(base64.b64decode(cursor + '=' * (-len(cursor) % 4), altchars=b'-_', validate=True))
            if value['version'] != 1 or value['query'] != fingerprint:
                raise ValueError()
            after, identity = datetime.fromisoformat(value['at']), value['id']
            if after.tzinfo is None or not isinstance(identity, str) or len(identity) > 200:
                raise ValueError()
        except (ValueError, KeyError, TypeError, UnicodeError) as error:
            raise ValueError('Invalid or outdated page cursor. Start from the first page.') from error
    filters = """($3::text='' OR strpos(lower(concat_ws(' ',r.data->>'name',r.data->>'instruction',r.data->>'requirementId')),lower($3))>0)
        AND ($4::text IN ('','all') OR ($4='healed' AND r.data->>'wasHealed'='true') OR ($4<>'healed' AND r.status=$4))
        AND ($5::text IN ('','all') OR COALESCE(NULLIF(r.data->>'category',''),'Manual')=$5)"""
    parameters = (team, kind, search, status, category)
    counts = await pool.fetchrow(f"""SELECT count(*) AS total,count(*) FILTER(WHERE {filters}) AS filtered
        FROM records r WHERE r.team_id=$1 AND r.kind=$2""", *parameters)
    projection = 'r.data'
    if kind == 'run':
        projection = """jsonb_build_object('id',r.data->'id','status',r.data->'status','savedAt',r.data->'savedAt',
            'createdAt',r.data->'createdAt','durationMs',r.data->'durationMs','runCount',r.data->'runCount',
            'totalCostUsd',r.data->'totalCostUsd','wasHealed',r.data->'wasHealed')"""
    rows = await pool.fetch(f"""SELECT r.id,r.created_at,{projection} AS data FROM records r
        WHERE r.team_id=$1 AND r.kind=$2 AND {filters}
        AND ($6::timestamptz IS NULL OR r.created_at<$6 OR (r.created_at=$6 AND r.id>$7))
        ORDER BY r.created_at DESC,r.id LIMIT $8""", *parameters, after, identity, limit + 1)
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        next_cursor = base64.urlsafe_b64encode(json.dumps({'version': 1, 'query': fingerprint,
            'at': last['created_at'].isoformat(), 'id': last['id']}).encode()).decode().rstrip('=')
    categories = []
    if kind == 'test':
        categories = [row['category'] for row in await pool.fetch("""SELECT DISTINCT COALESCE(NULLIF(data->>'category',''),'Manual') AS category
            FROM records WHERE team_id=$1 AND kind='test' ORDER BY category""", team)]
    return {'items': [json.loads(row['data']) if isinstance(row['data'], str) else row['data'] for row in rows[:limit]],
        'total': counts['total'], 'filteredTotal': counts['filtered'], 'nextCursor': next_cursor, 'categories': categories}
