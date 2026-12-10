"""Manual provisioning for a fresh dedicated team database; never startup writes."""
import argparse
import re
import psycopg
from stores.db import _build_conninfo


def bind(connection, team, expected_database):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', team): raise ValueError('Use a bounded team identifier.')
    connection.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ('hosted-database-binding',))
    actual = connection.execute('SELECT current_database() AS name').fetchone()
    actual = actual['name'] if isinstance(actual, dict) else actual[0]
    if actual != expected_database: raise ValueError('Database confirmation does not match.')
    previous = connection.execute('SELECT team_id FROM hosted_database_binding WHERE singleton=TRUE').fetchone()
    if previous:
        stored = previous['team_id'] if isinstance(previous, dict) else previous[0]
        if stored != team: raise ValueError('This database is bound to another team.')
        return
    for table in ('tests', 'test_revisions', 'runs', 'healed_selectors', 'background_jobs', 'agent_sessions', 'site_scans', 'target_auth_state',
                  'ai_requests', 'ai_daily_usage', 'ai_response_cache', 'reviewed_import_items', 'reviewed_import_previews', 'suite_schedules'):
        # Fixed application tables only, never identifiers from token or user input.
        if connection.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone(): raise ValueError('Bind only a fresh migrated database; existing data requires a reviewed migration.')
    connection.execute('INSERT INTO hosted_database_binding(singleton,team_id) VALUES (TRUE,%s)', (team,))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--team', required=True); parser.add_argument('--confirm-database', required=True)
    args = parser.parse_args()
    try:
        with psycopg.connect(_build_conninfo()) as connection: bind(connection, args.team, args.confirm_database)
    except Exception:
        print('Binding refused. Confirm the team, fresh database, migration and protected connection configuration.'); return 1
    print('Dedicated team database binding verified.'); return 0


if __name__ == '__main__': raise SystemExit(main())
