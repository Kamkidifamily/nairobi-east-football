from app import main
from fastapi.testclient import TestClient


def test_provider_fixture_does_not_overwrite_identical_local_record(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'db.sqlite')
    main.initialize()
    with main.connect() as db:
        league = db.execute("INSERT INTO competitions(name,season,provider_league_id,created_at) VALUES(?,?,?,?)", ('Grassroots',2026,222,main.now())).lastrowid
        h=main.ensure_team(db,'East United',league)
        a=main.ensure_team(db,'West City',league)
        local = db.execute("""INSERT INTO matches(competition_id,home_team_id,away_team_id,kickoff,status,
              home_goals,away_goals,source,updated_at) VALUES(?,?,?,?,?,?,?,'manual',?)""",
              (league,h,a,'2026-12-16T11:00:00+00:00','FT',3,1,main.now())).lastrowid
    fixture={'fixture':{'id':3,'date':'2026-12-16T14:00:00+03:00','status':{'short':'FT'}},
             'teams':{'home':{'id':20,'name':'East United'},'away':{'id':21,'name':'West City'}},
             'goals':{'home':1,'away':1}}
    with main.connect() as db:
        main.upsert_fixture(db,fixture,league)
        assert db.execute('SELECT count(*) FROM matches').fetchone()[0] == 1
        assert db.execute('SELECT home_goals FROM matches WHERE id=?',(local,)).fetchone()[0] == 3
        assert db.execute('SELECT count(*) FROM fixture_conflicts').fetchone()[0] == 1
