"""Content-addressed, immutable observation revisions behind the session contract."""
import hashlib
import json


async def encode_snapshots(connection, team, identity, data):
    graph = data.get('graph')
    states = graph.get('states') if isinstance(graph, dict) else None
    if not isinstance(states, list) or not states:
        return data
    encoded = [json.dumps(state, sort_keys=True, ensure_ascii=False, separators=(',', ':')) for state in states]
    refs = [hashlib.sha256(value.encode()).hexdigest() for value in encoded]
    known = {row['snapshot_id'] for row in await connection.fetch(
        'SELECT snapshot_id FROM agent_snapshots WHERE team_id=$1 AND session_id=$2 AND snapshot_id=ANY($3::text[])',
        team, identity, refs)}
    pending = {ref: value for ref, value in zip(refs, encoded) if ref not in known}
    if pending:
        await connection.executemany(
            'INSERT INTO agent_snapshots(team_id,session_id,snapshot_id,data) VALUES($1,$2,$3,$4::jsonb) ON CONFLICT DO NOTHING',
            [(team, identity, ref, value) for ref, value in pending.items()])
    return {**data, 'graph': {**graph, 'states': []},
        '_storageGraph': {'version': 2, 'sessionId': identity, 'refs': refs}}


async def hydrate_snapshots(connection, team, values):
    references = [data['_storageGraph'] for data in values if isinstance(data, dict) and '_storageGraph' in data]
    if not references:
        return values
    if any(ref.get('version') != 2 for ref in references):
        raise ValueError('Unsupported session snapshot storage version.')
    rows = await connection.fetch(
        'SELECT session_id,snapshot_id,data FROM agent_snapshots WHERE team_id=$1 AND session_id=ANY($2::text[]) AND snapshot_id=ANY($3::text[])',
        team, list({ref['sessionId'] for ref in references}), list({key for ref in references for key in ref['refs']}))
    snapshots = {(row['session_id'], row['snapshot_id']): row['data'] for row in rows}
    result = []
    for data in values:
        if not isinstance(data, dict) or '_storageGraph' not in data:
            result.append(data)
            continue
        reference = data['_storageGraph']
        states = []
        for key in reference['refs']:
            value = snapshots.get((reference['sessionId'], key))
            if value is None:
                raise ValueError('A persisted observation snapshot is missing; execution is paused.')
            # JSON decoding gives each revision independent objects, even for repeated references.
            states.append(json.loads(value) if isinstance(value, str) else json.loads(json.dumps(value)))
        result.append({**{key: value for key, value in data.items() if key != '_storageGraph'},
            'graph': {**data['graph'], 'states': states}})
    return result
