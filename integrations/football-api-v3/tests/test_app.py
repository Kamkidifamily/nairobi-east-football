import asyncio
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ['ADMIN_TOKEN'] = 'test-admin-token'
os.environ['API_FOOTBALL_KEY'] = 'test-provider-key'
os.environ['ENABLE_SCHEDULER'] = 'false'
_tmp = tempfile.TemporaryDirectory()
os.environ['DATABASE_PATH'] = str(Path(_tmp.name) / 'football.db')

from fastapi.testclient import TestClient
from app import main

AUTH = {'x-admin-token': 'test-admin-token'}


def mockfixture(fid=900, status='FT', hg=2, ag=1):
    return {'fixture': {'id': fid, 'date': '2026-12-16T14:00:00+03:00',
                        'status': {'short': status}, 'venue': {'name': 'Nairobi Stadium'}},
            'league': {'id': 555, 'season': 2026},
            'teams': {'home': {'id': 200, 'name': 'East United'}, 'away': {'id': 201, 'name': 'West City'}},
            'goals': {'home': hg, 'away': ag}}


def test_all():
    with TestClient(main.app) as c:
        assert c.get('/').status_code == 200
        assert c.get('/api/v1/health').json()['provider'] == 'API-Football v3'
        assert c.post('/api/v1/competitions', json={'name': 'Not allowed', 'season': 2026}).status_code == 401
        r = c.post('/api/v1/competitions', headers=AUTH,
                   json={'name': 'Local Nairobi Cup', 'season': 2026})
        assert r.status_code == 201, r.text
        local_id = r.json()['id']
        bad = {'competition_id': local_id, 'home_team': 'East United', 'away_team': 'East United',
               'kickoff': '2026-12-16T12:00:00Z'}
        assert c.post('/api/v1/matches', headers=AUTH, json=bad).status_code == 422
        manual = {**bad, 'away_team': 'West City', 'status': 'FT', 'home_goals': 3, 'away_goals': 1}
        r = c.post('/api/v1/matches', headers=AUTH, json=manual)
        assert r.status_code == 201, r.text
        mid = r.json()['id']
        assert c.get(f'/api/v1/competitions/{local_id}/standings').json()['groups'][0][0]['points'] == 3
        assert len(c.get(f'/api/v1/competitions/{local_id}/fixtures?status=finished').json()) == 1
        assert c.patch(f'/api/v1/matches/{mid}', headers=AUTH,
                       json={'status': 'FT', 'home_goals': 0, 'away_goals': 0}).status_code == 200
        result = c.get(f'/api/v1/competitions/{local_id}/standings').json()['groups'][0]
        assert all(r['points'] == 1 for r in result)
        assert c.post('/api/v1/matches', headers=AUTH,
            json={**bad, 'away_team': 'Another', 'kickoff': 'bad'}).status_code == 422
        assert c.post('/api/v1/matches', headers=AUTH,
            json={**bad, 'away_team': 'Another', 'status': 'FT'}).status_code == 422
        comp = c.post('/api/v1/competitions', headers=AUTH,
                 json={'name': 'External League', 'season': 2026, 'provider_league_id': 555})
        ext_id = comp.json()['id']
        assert c.post('/api/v1/competitions', headers=AUTH,
                 json={'name': 'External League', 'season': 2026, 'provider_league_id': 555}).status_code == 409
        async def fake_upstream(client, endpoint, params):
            if endpoint == 'fixtures' and params.get('live') == 'all':
                return [mockfixture(status='1H', hg=1, ag=0)], {'total': 1}, '90'
            if endpoint == 'fixtures':
                return [mockfixture()], {'total': 1}, '92'
            if endpoint == 'standings':
                return [{'league': {'standings': [[{'rank': 1, 'team': {'name': 'East United'},
                                      'all': {'played': 1, 'win': 1, 'draw': 0, 'lose': 0},
                                      'goalsDiff': 1, 'points': 3}]]}}], {}, '91'
            assert False, endpoint
        with patch.object(main, 'upstream', side_effect=fake_upstream):
            r = c.post('/api/v1/sync/run?mode=season', headers=AUTH)
            assert r.status_code == 200, r.text
            assert r.json()['results'][0]['fixtures'] == 1
            r = c.post('/api/v1/sync/run?mode=season', headers=AUTH)
            assert r.status_code == 200
            assert len(c.get(f'/api/v1/competitions/{ext_id}/fixtures').json()) == 1
            official = c.get(f'/api/v1/competitions/{ext_id}/standings').json()
            assert official['source'] == 'provider'
            assert official['groups'][0][0]['points'] == 3
            imported = c.get(f'/api/v1/competitions/{ext_id}/fixtures').json()[0]
            assert imported['home_goals'] == 2
            assert imported['kickoff'].endswith('+00:00')
            assert c.patch(f"/api/v1/matches/{imported['id']}", headers=AUTH,
                           json={'status': 'FT', 'home_goals': 10, 'away_goals': 0}).status_code == 409
            r = c.post('/api/v1/sync/run?mode=live', headers=AUTH)
            assert r.status_code == 200
            assert len(c.get('/api/v1/live').json()['matches']) == 1
            live = c.get(f'/api/v1/competitions/{ext_id}/fixtures?status=live').json()
            assert live[0]['home_goals'] == 1
            assert c.get('/api/v1/sync/status').json()['status']
            suggestions = c.get('/api/v1/mappings/suggestions', headers=AUTH,
                                params={'competition_id': ext_id, 'name': 'East united'}).json()
            assert suggestions['suggestions'][0]['similarity'] == 1.0
        async def broken(*args, **kwargs):
            raise RuntimeError('Upstream unavailable')
        with patch.object(main, 'upstream', side_effect=broken):
            fail = c.post('/api/v1/sync/run?mode=season', headers=AUTH).json()
            assert fail['results'][0]['error']
            assert len(c.get(f'/api/v1/competitions/{ext_id}/fixtures').json()) == 1
            assert c.get('/api/v1/sync/status').json()['status'][0]
        assert c.post('/api/v1/mappings', headers=AUTH,
                 json={'local_team_id': 9999, 'provider_team_id': 9009}).status_code == 404


def test_protection_and_mapping():
    with TestClient(main.app) as c:
        assert c.post('/api/v1/sync/run?mode=all').status_code == 401
        assert c.post('/api/v1/mappings/ai-suggest', headers=AUTH,
                      json={'external_team_name':'East United','competition_id':1}).status_code == 503
        assert c.get('/api/v1/mappings/suggestions?name=Test').status_code == 401
        assert c.get('/api/v1/competitions/999/standings').status_code == 404
        assert c.get('/api/v1/competitions/999/fixtures').status_code == 404


def test_provider_league_discovery():
    async def fake_upstream(client, endpoint, params):
        assert endpoint == 'leagues'
        assert params['country'] == 'Kenya'
        return [{'league': {'id': 200, 'name': 'League A', 'type': 'League'}}], {}, '81'
    with TestClient(main.app) as c, patch.object(main, 'upstream', side_effect=fake_upstream):
        assert c.get('/api/v1/provider/leagues').status_code == 401
        output = c.get('/api/v1/provider/leagues', headers=AUTH).json()
        assert output['leagues'] == [{'id': 200, 'name': 'League A', 'type': 'League'}]
