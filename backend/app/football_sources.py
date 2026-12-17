"""Admin-only, read-only official-source discovery and optional AI match suggestions.

Candidate standings / API-Football league hits are NOT registration evidence. This
module has no calls to db.add, db.flush or db.commit and never creates clubs.
"""
import os
from difflib import SequenceMatcher

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from . import models
from .database import SessionLocal

OFFICIAL_SITE = 'https://fkfnairobieast.co.ke'
SEASON = '2026/27'
PILOT_ID = 2  # Must ALSO match the season/category/level/zone fields in DB.
PILOT = ('Men', 'Regional', 'Zone B')
# Source candidates are illustrative only; none represents a registration register.
PUBLISHED_PILOT = (
    (1, 'New Njiru FC'), (2, 'Terror Squad FC'),
    (3, 'Santos Hotspur'), (4, 'Dandora Rangers FC'),
    (17, '44 Bulldogs FC'), (18, 'Kuza FC'),
    (19, 'Solmart FC'), (20, 'GLGlorions FC'),
)


def expected_competitions():
    return ([("Men", "Regional", z) for z in ('Zone A', 'Zone B')]
            + [("Men", "County", z) for z in ('Zone A', 'Zone B', 'Zone C', 'Zone D')]
            + [("Men", "Sub-County", z) for z in ('Zone A', 'Zone B', 'Zone C', 'Zone D')]
            + [('Women', 'Regional', 'Branch-wide'), ('Women', 'County', 'Branch-wide'),
               ('Youth', 'Youth', 'Branch-wide')])


def validated_catalog(db):
    expected = set(expected_competitions())
    rows = db.query(models.Competition).filter_by(season=SEASON).all()
    keys = [(x.category, x.level, x.zone) for x in rows]
    # Refuse silent ID/zone reassignment; do not modify any competition record.
    if len(rows) != 13 or len(set(keys)) != 13 or set(keys) != expected:
        raise HTTPException(409, '2026/27 setup differs from the 13 competition source catalog; review manually')
    return [{
        'competition_id': row.id, 'name': row.name, 'category': row.category,
        'level': row.level, 'zone': row.zone, 'season': row.season,
        'source_url': OFFICIAL_SITE + ('/leagues/men-regional?zone=B' if
            (row.category, row.level, row.zone) == PILOT else '/'),
        'source_status': 'candidate_only', 'season_verified': False,
        'registration_roster_verified': False,
        'provider_counterpart': 'not_confirmed' if row.category != 'Youth' else 'no_confirmed_youth_counterpart',
    } for row in sorted(rows, key=lambda r: (r.category, r.level, r.zone))]


def pilot_competition(db, competition_id):
    validated_catalog(db)
    item = db.get(models.Competition, competition_id)
    if (competition_id != PILOT_ID or not item or item.season != SEASON or
            (item.category, item.level, item.zone) != PILOT):
        raise HTTPException(409, 'Read-only pilot is restricted to competition id=2, Men Regional Zone B, 2026/27')
    return item


def _normalize(value):
    from .football_live import normalized
    return normalized(value)


def candidate_matches(name, clubs, limit=5):
    target = _normalize(name)
    if not target:
        return {'exact_club_id': None, 'suggestions': [], 'review_required': True}
    exact = [c for c in clubs if _normalize(c.name) == target]
    ranked = sorted(((round(SequenceMatcher(None, target, _normalize(c.name)).ratio(), 4), c)
                     for c in clubs), key=lambda p: (-p[0], p[1].id))
    return {
        'exact_club_id': exact[0].id if len(exact) == 1 else None,
        'suggestions': [{'club_id': c.id, 'name': c.name, 'similarity': score}
                        for score, c in ranked[:limit] if score >= 0.35],
        'review_required': True,
        'ambiguous_exact': len(exact) > 1,
    }


def discover(db, competition_id):
    pilot_competition(db, competition_id)
    clubs = db.query(models.Club).all()
    return {
        'competition_id': competition_id, 'source_url': OFFICIAL_SITE + '/',
        'source_type': 'partial_standings', 'source_status': 'source_candidate',
        'published_count': 8, 'standings_total': 20, 'observed_on': '2026-12-17',
        'season_verified': False, 'registration_roster_verified': False,
        'auto_enrollment_authorized': False,
        'warning': 'Standings, fuzzy matches and AI suggestions cannot establish season registration.',
        'teams': [{'published_position': pos, 'name': name, 'evidence_type': 'standings',
                   'season_verified': False, 'registration_verified': False,
                   **candidate_matches(name, clubs)} for pos, name in PUBLISHED_PILOT],
    }


class AISuggest(BaseModel):
    competition_id: int = Field(gt=0)


async def ai_suggestions(discovery):
    """Model may rank only supplied local IDs; never write or claim verified evidence."""
    if os.getenv('NEF_AI_MATCH_ENABLED', 'false').lower() != 'true':
        raise HTTPException(503, 'AI suggestions are disabled')
    key, model = os.getenv('OPENAI_API_KEY'), os.getenv('NEF_AI_MATCH_MODEL')
    if not key or not model:
        raise HTTPException(503, 'AI key/model not configured')
    import json
    candidates = [{'name': x['name'], 'candidates': x['suggestions']} for x in discovery['teams']]
    system = ('Recommend local club IDs only from the candidate lists. Return JSON {"matches": '
              '[{"name":"...","club_id":integer_or_null}]}. These are UNVERIFIED suggestions; '
              'no enrollment, registration or source assertions.')
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            response = await client.post('https://api.openai.com/v1/chat/completions',
                headers={'Authorization': 'Bearer ' + key}, json={
                    'model': model, 'temperature': 0, 'response_format': {'type': 'json_object'},
                    'messages': [{'role': 'system', 'content': system},
                                 {'role': 'user', 'content': json.dumps(candidates)}]})
            response.raise_for_status()
            raw = json.loads(response.json()['choices'][0]['message']['content'])
        except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError) as exc:
            raise HTTPException(502, 'AI suggestions unavailable or malformed') from exc
    supplied = {x['name']: {c['club_id'] for c in x['suggestions']} for x in discovery['teams']}
    matches = raw.get('matches', []) if isinstance(raw, dict) else []
    if not isinstance(matches, list):
        raise HTTPException(502, 'AI response malformed')
    clean = []
    seen = set()
    for item in matches:
        if not isinstance(item, dict):
            continue
        name, ident = item.get('name'), item.get('club_id')
        if name in supplied and name not in seen and (ident is None or (type(ident) is int and ident in supplied[name])):
            clean.append({'name': name, 'suggested_club_id': ident, 'review_required': True})
            seen.add(name)
    return {'matches': clean, 'registration_roster_verified': False,
            'auto_enrollment_authorized': False, 'source': 'optional_ai_review_only'}


async def provider_candidates():
    if not os.getenv('API_FOOTBALL_KEY'):
        return {'status': 'key_not_configured', 'suggestions': []}
    # Provider league names are leads, not local league IDs. Never persist links.
    try:
        async with httpx.AsyncClient(base_url='https://v3.football.api-sports.io', timeout=12.0) as client:
            response = await client.get('/leagues', params={'country': 'Kenya', 'season': 2026},
                                        headers={'x-apisports-key': os.environ['API_FOOTBALL_KEY']})
            response.raise_for_status()
            data = response.json()
        if not isinstance(data, dict) or data.get('errors') or not isinstance(data.get('response'), list):
            raise ValueError('Bad response')
        suggestions = []
        for entry in data['response'][:100]:
            league = entry.get('league', {}) if isinstance(entry, dict) else {}
            if isinstance(league, dict) and type(league.get('id')) is int:
                name = str(league.get('name') or '')
                text = name.casefold()
                # Kenya as a country is insufficient: require a plausible branch/level name.
                if not (('nairobi' in text and ('east' in text or 'regional' in text))
                        or ('fkf' in text and 'nairobi' in text)):
                    continue
                suggestions.append({'league_id': league['id'], 'name': name,
                                    'status': 'unverified_provider_candidate',
                                    'filter': 'kenya_2026_nairobi_east_or_regional'})
        return {'status': 'review_only', 'suggestions': suggestions}
    except (httpx.HTTPError, ValueError, TypeError):
        return {'status': 'provider_query_failed', 'suggestions': []}


def install(app, current_admin):
    router = APIRouter(prefix='/api/football/sources', tags=['Football sources'],
                       dependencies=[Depends(current_admin)])

    @router.get('/catalog')
    def catalog():
        db = SessionLocal()
        try:
            return {'competitions': validated_catalog(db), 'registration_roster_verified': False}
        finally:
            db.rollback(); db.close()

    @router.get('/discover')
    async def discovery(competition_id: int, probe_official_site: bool = False,
                        include_provider: bool = False):
        db = SessionLocal()
        try:
            data = discover(db, competition_id)
        finally:
            db.rollback(); db.close()
        if probe_official_site:
            try:
                async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
                    response = await client.get(OFFICIAL_SITE + '/leagues/men-regional?zone=B')
                data['official_site_probe'] = {'reachable': 200 <= response.status_code < 400}
            except httpx.HTTPError:
                data['official_site_probe'] = {'reachable': False}
            data['official_site_probe']['not_registration_evidence'] = True
        if include_provider:
            data['provider_candidates'] = await provider_candidates()
        return data

    @router.post('/ai/suggest')
    async def suggest(body: AISuggest):
        db = SessionLocal()
        try:
            data = discover(db, body.competition_id)
        finally:
            db.rollback(); db.close()
        return await ai_suggestions(data)

    app.include_router(router)
