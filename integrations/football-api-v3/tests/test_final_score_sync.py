"""Regression: full-time results must be fetched after a match leaves live feed."""
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import main


def fixture(status, home, away):
    return {
        'fixture': {'id': 67001, 'date': '2026-12-16T14:00:00+03:00',
                    'status': {'short': status}},
        'league': {'id': 555, 'season': 2026},
        'teams': {'home': {'id': 100, 'name': 'East'},
                  'away': {'id': 101, 'name': 'West'}},
        'goals': {'home': home, 'away': away}
    }


def test_final_score_is_synced_after_fixture_disappears_from_live_feed(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'football.db')
    monkeypatch.setattr(main, 'ADMIN_TOKEN', 'test-secret')
    monkeypatch.setattr(main, 'PROVIDER_KEY', 'fake-provider-key')
    monkeypatch.setattr(main, 'SCHEDULER', False)
    with TestClient(main.app) as client:
        auth = {'x-admin-token': main.ADMIN_TOKEN}
        created = client.post('/api/v1/competitions', headers=auth, json={
            'name': 'Test API League', 'season': 2026, 'provider_league_id': 555
        })
        assert created.status_code == 201
        cid = created.json()['id']

        async def first_live(_client, endpoint, params):
            assert endpoint == 'fixtures' and params == {'live': 'all'}
            return [fixture('2H', 1, 0)], {'total': 1}, '90'

        with patch.object(main, 'upstream', side_effect=first_live):
            synced = client.post('/api/v1/sync/run?mode=live', headers=auth)
        assert synced.status_code == 200
        assert synced.json()['results'][0]['updated'] == 1
        assert len(client.get('/api/v1/live').json()['matches']) == 1

        async def after_full_time(_client, endpoint, params):
            assert endpoint == 'fixtures'
            if params == {'live': 'all'}:
                return [], {'total': 1}, '87'
            assert params == {'ids': '67001'}
            return [fixture('FT', 2, 1)], {'total': 1}, '86'

        with patch.object(main, 'upstream', side_effect=after_full_time):
            synced = client.post('/api/v1/sync/run?mode=live', headers=auth)
        assert synced.status_code == 200
        assert synced.json()['results'][0]['rechecked'] == 1
        assert client.get('/api/v1/live').json()['matches'] == []
        results = client.get(f'/api/v1/competitions/{cid}/fixtures?status=finished').json()
        assert len(results) == 1
        assert (results[0]['home_goals'], results[0]['away_goals']) == (2, 1)
        assert results[0]['source'] == 'provider'
        with main.connect() as db:
            assert db.execute('SELECT count(*) FROM matches').fetchone()[0] == 1
