import os, uuid
from pathlib import Path
from datetime import datetime
from typing import Any
from fastapi import FastAPI, Depends, HTTPException, Query, UploadFile, File, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.exc import IntegrityError
from .database import Base, engine, get_db, SessionLocal
from . import models, schemas
from .security import current_admin, verify_password, make_token, hash_password

ROOT = Path(__file__).resolve().parent.parent
UPLOAD_DIR = ROOT / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
Base.metadata.create_all(bind=engine)
app = FastAPI(title="Nairobi East Football API", version="2.0.0", description="Grassroots football competitions, clubs, squads, fixtures, match events and statistics.")
origins = [x.strip() for x in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if x.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")

class LiveConnections:
    def __init__(self): self.clients: set[WebSocket] = set()
    async def connect(self, ws: WebSocket): await ws.accept(); self.clients.add(ws)
    def disconnect(self, ws: WebSocket): self.clients.discard(ws)
    async def broadcast(self, payload: dict[str, Any]):
        dead=[]
        for ws in list(self.clients):
            try: await ws.send_json(payload)
            except Exception: dead.append(ws)
        for ws in dead: self.disconnect(ws)
live = LiveConnections()

@app.websocket("/ws/live")
async def live_socket(ws: WebSocket):
    await live.connect(ws)
    try:
        while True: await ws.receive_text()
    except WebSocketDisconnect: live.disconnect(ws)

@app.on_event("startup")
def seed():
    if os.getenv("APP_ENV", "development").lower() == "production":
        if os.getenv("SECRET_KEY", "dev-only-change-this-secret") == "dev-only-change-this-secret":
            raise RuntimeError("Set a strong SECRET_KEY before production startup")
        if os.getenv("ADMIN_PASSWORD", "ChangeMe123!") == "ChangeMe123!":
            raise RuntimeError("Set a unique ADMIN_PASSWORD before production startup")
    db = SessionLocal()
    try:
        if not db.query(models.Competition).first():
            items=[]
            for zone in ["Zone A", "Zone B"]: items.append(("Men's Regional League", "Men", "Regional", zone))
            for zone in ["Zone A", "Zone B", "Zone C", "Zone D"]: items.append(("Men's County League", "Men", "County", zone))
            for zone in ["Zone A", "Zone B", "Zone C", "Zone D"]: items.append(("Men's Sub-County League", "Men", "Sub-County", zone))
            items += [("Women's Regional League", "Women", "Regional", "Branch-wide"), ("Women's County League", "Women", "County", "Branch-wide"), ("Youth League", "Youth", "Youth", "Branch-wide")]
            for name, category, level, zone in items:
                db.add(models.Competition(name=name, category=category, level=level, zone=zone, season="2026/27", status="Setup", description="Proposed competition structure; confirm official zones and registrations before publication."))
            db.flush()
        # Idempotently complete the proposed four-zone County and Sub-County setup
        # for databases created by the earlier seven-competition scaffold.
        for level in ["County", "Sub-County"]:
            existing = db.query(models.Competition).filter_by(category="Men", level=level, season="2026/27").all()
            existing_zones = {x.zone for x in existing}
            placeholder = next((x for x in existing if x.zone == "To be confirmed" and not x.matches and not x.entries), None)
            if placeholder and "Zone A" not in existing_zones:
                placeholder.zone = "Zone A"
                existing_zones.add("Zone A")
            for zone in ["Zone A", "Zone B", "Zone C", "Zone D"]:
                if zone not in existing_zones:
                    db.add(models.Competition(name=f"Men's {level} League", category="Men", level=level, zone=zone, season="2026/27", status="Setup", description="Proposed zone; confirm official geographical allocation before publication."))
        if not db.query(models.AdminUser).first():
            email=os.getenv("ADMIN_EMAIL", "admin@nairobieastfootball.local")
            password=os.getenv("ADMIN_PASSWORD", "ChangeMe123!")
            db.add(models.AdminUser(email=email, password_hash=hash_password(password)))
        db.commit()
    finally: db.close()

@app.get("/api/health")
def health(): return {"status":"ok", "service":"Nairobi East Football API", "version":"2.0.0"}
@app.post("/api/auth/login", response_model=schemas.TokenOut)
def login(data: schemas.LoginIn, db: Session=Depends(get_db)):
    user=db.query(models.AdminUser).filter_by(email=data.email, active=True).first()
    if not user or not verify_password(data.password, user.password_hash): raise HTTPException(401,"Incorrect email or password")
    return {"access_token":make_token(user.email)}

@app.get("/api/competitions", response_model=list[schemas.CompetitionOut])
def competitions(db: Session=Depends(get_db), season: str|None=None, level: str|None=None):
    q=db.query(models.Competition)
    if season: q=q.filter_by(season=season)
    if level: q=q.filter_by(level=level)
    return q.order_by(models.Competition.category, models.Competition.level, models.Competition.zone).all()
@app.post("/api/competitions", response_model=schemas.CompetitionOut)
def add_competition(data: schemas.CompetitionIn, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=models.Competition(**data.model_dump()); db.add(obj); db.commit(); db.refresh(obj); return obj
@app.put("/api/competitions/{item_id}", response_model=schemas.CompetitionOut)
def update_competition(item_id: int, data: schemas.CompetitionIn, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=db.get(models.Competition,item_id)
    if not obj: raise HTTPException(404,"Competition not found")
    for k,v in data.model_dump().items(): setattr(obj,k,v)
    db.commit(); db.refresh(obj); return obj
@app.delete("/api/competitions/{item_id}")
def delete_competition(item_id: int, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=db.get(models.Competition,item_id)
    if not obj: raise HTTPException(404,"Competition not found")
    if db.query(models.Match).filter_by(competition_id=item_id).first(): raise HTTPException(409,"Remove or reassign this competition's matches before deleting it")
    db.delete(obj); db.commit(); return {"deleted":True}

@app.get("/api/clubs", response_model=list[schemas.ClubOut])
def clubs(db: Session=Depends(get_db), search: str=""):
    q=db.query(models.Club)
    if search: q=q.filter(models.Club.name.ilike(f"%{search}%"))
    return q.order_by(models.Club.name).all()
@app.post("/api/clubs", response_model=schemas.ClubOut)
def add_club(data: schemas.ClubIn, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=models.Club(**data.model_dump()); db.add(obj)
    try: db.commit()
    except IntegrityError: db.rollback(); raise HTTPException(409,"Club already exists")
    db.refresh(obj); return obj
@app.put("/api/clubs/{item_id}", response_model=schemas.ClubOut)
def update_club(item_id: int, data: schemas.ClubIn, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=db.get(models.Club,item_id)
    if not obj: raise HTTPException(404,"Club not found")
    for k,v in data.model_dump().items(): setattr(obj,k,v)
    try: db.commit()
    except IntegrityError: db.rollback(); raise HTTPException(409,"Another club already uses this name")
    db.refresh(obj); return obj
@app.delete("/api/clubs/{item_id}")
def delete_club(item_id: int, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=db.get(models.Club,item_id)
    if not obj: raise HTTPException(404,"Club not found")
    if db.query(models.Match).filter((models.Match.home_club_id==item_id)|(models.Match.away_club_id==item_id)).first(): raise HTTPException(409,"This club has match records and cannot be deleted")
    db.delete(obj); db.commit(); return {"deleted":True}
@app.post("/api/clubs/{club_id}/badge")
async def upload_badge(club_id: int, file: UploadFile=File(...), db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    club=db.get(models.Club,club_id)
    if not club: raise HTTPException(404,"Club not found")
    allowed={"image/png":".png","image/jpeg":".jpg","image/webp":".webp","image/svg+xml":".svg"}
    if file.content_type not in allowed: raise HTTPException(415,"Upload a PNG, JPG, WEBP or SVG image")
    data=await file.read()
    if len(data)>3*1024*1024: raise HTTPException(413,"Badge image must be 3 MB or smaller")
    name=f"club-{club_id}-{uuid.uuid4().hex}{allowed[file.content_type]}"
    (UPLOAD_DIR/name).write_bytes(data)
    club.badge_url=f"/uploads/{name}"; db.commit()
    return {"badge_url":club.badge_url}

@app.post("/api/competitions/{competition_id}/clubs/{club_id}")
def add_entry(competition_id: int, club_id: int, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    if not db.get(models.Competition,competition_id) or not db.get(models.Club,club_id): raise HTTPException(404,"Competition or club not found")
    if db.query(models.CompetitionEntry).filter_by(competition_id=competition_id,club_id=club_id).first(): raise HTTPException(409,"Club already entered")
    db.add(models.CompetitionEntry(competition_id=competition_id,club_id=club_id)); db.commit(); return {"added":True}
@app.delete("/api/competitions/{competition_id}/clubs/{club_id}")
def remove_entry(competition_id: int, club_id: int, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    row=db.query(models.CompetitionEntry).filter_by(competition_id=competition_id,club_id=club_id).first()
    if not row: raise HTTPException(404,"Competition entry not found")
    db.delete(row); db.commit(); return {"deleted":True}
@app.get("/api/competitions/{competition_id}/clubs", response_model=list[schemas.ClubOut])
def competition_clubs(competition_id: int, db: Session=Depends(get_db)):
    rows=db.query(models.CompetitionEntry).options(joinedload(models.CompetitionEntry.club)).filter_by(competition_id=competition_id).all()
    return [x.club for x in rows]

@app.get("/api/players", response_model=list[schemas.PlayerOut])
def players(club_id: int|None=None, season: str|None=None, db: Session=Depends(get_db)):
    q=db.query(models.Player)
    if club_id: q=q.filter_by(club_id=club_id)
    if season: q=q.filter_by(season=season)
    return q.order_by(models.Player.full_name).all()
@app.post("/api/players", response_model=schemas.PlayerOut)
def add_player(data: schemas.PlayerIn, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    if not db.get(models.Club,data.club_id): raise HTTPException(404,"Club not found")
    obj=models.Player(**data.model_dump()); db.add(obj); db.commit(); db.refresh(obj); return obj
@app.put("/api/players/{player_id}", response_model=schemas.PlayerOut)
def update_player(player_id: int, data: schemas.PlayerIn, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=db.get(models.Player,player_id)
    if not obj: raise HTTPException(404,"Player not found")
    for k,v in data.model_dump().items(): setattr(obj,k,v)
    db.commit(); db.refresh(obj); return obj
@app.delete("/api/players/{player_id}")
def delete_player(player_id: int, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=db.get(models.Player,player_id)
    if not obj: raise HTTPException(404,"Player not found")
    db.delete(obj); db.commit(); return {"deleted":True}

@app.get("/api/matches")
def matches(db: Session=Depends(get_db), competition_id: int|None=None, status: str|None=None, limit: int=Query(100,le=500)):
    q=db.query(models.Match).options(joinedload(models.Match.home_club),joinedload(models.Match.away_club),joinedload(models.Match.competition))
    if competition_id: q=q.filter_by(competition_id=competition_id)
    if status: q=q.filter(models.Match.status==status)
    rows=q.order_by(models.Match.kickoff.desc()).limit(limit).all()
    return [{"id":m.id,"competition_id":m.competition_id,"competition":m.competition.name,"zone":m.competition.zone,"home_club_id":m.home_club_id,"away_club_id":m.away_club_id,"home":m.home_club.name,"away":m.away_club.name,"home_badge":m.home_club.badge_url,"away_badge":m.away_club.badge_url,"kickoff":m.kickoff.isoformat(),"venue":m.venue,"status":m.status,"home_score":m.home_score,"away_score":m.away_score,"round_name":m.round_name,"notes":m.notes} for m in rows]
def validate_match(data,db):
    if data.home_club_id==data.away_club_id: raise HTTPException(400,"A club cannot play itself")
    for cid in [data.home_club_id,data.away_club_id]:
        if not db.get(models.Club,cid): raise HTTPException(404,"Club not found")
    if not db.get(models.Competition,data.competition_id): raise HTTPException(404,"Competition not found")
@app.post("/api/matches", response_model=schemas.MatchOut)
async def add_match(data: schemas.MatchIn, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    validate_match(data,db); obj=models.Match(**data.model_dump()); db.add(obj); db.commit(); db.refresh(obj); await live.broadcast({"type":"match_created","match_id":obj.id}); return obj
@app.put("/api/matches/{item_id}", response_model=schemas.MatchOut)
async def update_match(item_id: int, data: schemas.MatchIn, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=db.get(models.Match,item_id)
    if not obj: raise HTTPException(404,"Match not found")
    validate_match(data,db)
    for k,v in data.model_dump().items(): setattr(obj,k,v)
    db.commit(); db.refresh(obj); await live.broadcast({"type":"match_updated","match_id":obj.id}); return obj
@app.delete("/api/matches/{item_id}")
def delete_match(item_id: int, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=db.get(models.Match,item_id)
    if not obj: raise HTTPException(404,"Match not found")
    db.delete(obj); db.commit(); return {"deleted":True}

@app.get("/api/matches/{match_id}/events", response_model=list[schemas.MatchEventOut])
def match_events(match_id: int, db: Session=Depends(get_db)):
    if not db.get(models.Match,match_id): raise HTTPException(404,"Match not found")
    return db.query(models.MatchEvent).filter_by(match_id=match_id).order_by(models.MatchEvent.minute,models.MatchEvent.id).all()
@app.post("/api/matches/{match_id}/events", response_model=schemas.MatchEventOut)
async def add_match_event(match_id: int, data: schemas.MatchEventIn, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    match=db.get(models.Match,match_id)
    if not match: raise HTTPException(404,"Match not found")
    allowed={"Goal","Own goal","Yellow card","Red card","Substitution","Penalty missed","Half-time","Full-time","Note"}
    if data.event_type not in allowed: raise HTTPException(422,"Unsupported match event type")
    if data.club_id and data.club_id not in [match.home_club_id,match.away_club_id]: raise HTTPException(400,"Event club must be one of the teams")
    if data.player_id:
        player=db.get(models.Player,data.player_id)
        if not player: raise HTTPException(404,"Player not found")
        if data.club_id and player.club_id != data.club_id: raise HTTPException(400,"Player does not belong to the selected team")
    if data.related_player_id:
        related=db.get(models.Player,data.related_player_id)
        if not related: raise HTTPException(404,"Related player not found")
    event=models.MatchEvent(match_id=match_id,**data.model_dump()); db.add(event)
    if data.event_type in ["Goal","Own goal"] and data.club_id:
        home_side=data.club_id==match.home_club_id
        if data.event_type=="Goal":
            if home_side: match.home_score=(match.home_score or 0)+1
            else: match.away_score=(match.away_score or 0)+1
        else:
            if home_side: match.away_score=(match.away_score or 0)+1
            else: match.home_score=(match.home_score or 0)+1
        match.status="Live"
    if data.event_type=="Half-time": match.status="Half-time"
    if data.event_type=="Full-time": match.status="Played"
    db.commit(); db.refresh(event)
    await live.broadcast({"type":"match_event","match_id":match_id,"event_type":data.event_type,"home_score":match.home_score,"away_score":match.away_score,"status":match.status})
    return event
@app.delete("/api/matches/{match_id}/events/{event_id}")
async def delete_match_event(match_id: int,event_id: int,db: Session=Depends(get_db),_: models.AdminUser=Depends(current_admin)):
    event=db.query(models.MatchEvent).filter_by(id=event_id,match_id=match_id).first()
    if not event: raise HTTPException(404,"Match event not found")
    match=db.get(models.Match,match_id)
    # Score correction is deliberately not guessed when deleting goal events; administrator must correct score in match edit.
    db.delete(event); db.commit(); await live.broadcast({"type":"match_event_deleted","match_id":match_id}); return {"deleted":True,"score_correction":"Review and correct the match score manually if the deleted event was a goal."}

@app.get("/api/standings/{competition_id}")
def standings(competition_id: int, db: Session=Depends(get_db)):
    comp=db.get(models.Competition,competition_id)
    if not comp: raise HTTPException(404,"Competition not found")
    entries=db.query(models.CompetitionEntry).options(joinedload(models.CompetitionEntry.club)).filter_by(competition_id=competition_id).all()
    stats={e.club_id:{"club_id":e.club_id,"club":e.club.name,"played":0,"won":0,"drawn":0,"lost":0,"gf":0,"ga":0,"gd":0,"points":0,"form":[]} for e in entries}
    games=db.query(models.Match).filter_by(competition_id=competition_id,status="Played").order_by(models.Match.kickoff).all()
    for m in games:
        if m.home_score is None or m.away_score is None: continue
        for cid in [m.home_club_id,m.away_club_id]:
            if cid not in stats:
                club=db.get(models.Club,cid); stats[cid]={"club_id":cid,"club":club.name if club else "Unknown club","played":0,"won":0,"drawn":0,"lost":0,"gf":0,"ga":0,"gd":0,"points":0,"form":[]}
        h,a=stats[m.home_club_id],stats[m.away_club_id]
        h["played"]+=1; a["played"]+=1; h["gf"]+=m.home_score; h["ga"]+=m.away_score; a["gf"]+=m.away_score; a["ga"]+=m.home_score
        if m.home_score>m.away_score: h["won"]+=1; h["points"]+=3; a["lost"]+=1; h["form"].append("W"); a["form"].append("L")
        elif m.home_score<m.away_score: a["won"]+=1; a["points"]+=3; h["lost"]+=1; h["form"].append("L"); a["form"].append("W")
        else: h["drawn"]+=1; a["drawn"]+=1; h["points"]+=1; a["points"]+=1; h["form"].append("D"); a["form"].append("D")
    result=list(stats.values())
    for row in result: row["gd"]=row["gf"]-row["ga"]; row["form"]=row["form"][-5:]
    result.sort(key=lambda x:(-x["points"],-x["gd"],-x["gf"],x["club"].lower()))
    for i,row in enumerate(result,1): row["position"]=i
    return {"competition":comp.name,"season":comp.season,"zone":comp.zone,"standings":result,"note":"Calculated from matches marked Played in this platform."}
@app.get("/api/statistics/players")
def player_statistics(competition_id: int|None=None, db: Session=Depends(get_db)):
    q=db.query(models.MatchEvent).join(models.Match,models.MatchEvent.match_id==models.Match.id).filter(models.Match.status=="Played")
    if competition_id: q=q.filter(models.Match.competition_id==competition_id)
    rows=q.all(); totals={}
    def record(player_id, metric):
        if not player_id: return
        player=db.get(models.Player,player_id)
        if not player: return
        item=totals.setdefault(player_id,{"player_id":player_id,"player":player.full_name,"club_id":player.club_id,"goals":0,"assists":0,"yellow_cards":0,"red_cards":0})
        item[metric]+=1
    for event in rows:
        if event.event_type=="Goal":
            record(event.player_id,"goals")
            record(event.related_player_id,"assists")
        elif event.event_type=="Yellow card": record(event.player_id,"yellow_cards")
        elif event.event_type=="Red card": record(event.player_id,"red_cards")
    return sorted(totals.values(),key=lambda x:(-x["goals"],-x["assists"],x["player"].lower()))

@app.get("/api/news", response_model=list[schemas.NewsOut])
def news(db: Session=Depends(get_db), all_items: bool=False):
    q=db.query(models.NewsArticle)
    if not all_items: q=q.filter_by(published=True)
    return q.order_by(models.NewsArticle.created_at.desc()).limit(100).all()
@app.post("/api/news", response_model=schemas.NewsOut)
def add_news(data: schemas.NewsIn, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=models.NewsArticle(**data.model_dump()); db.add(obj); db.commit(); db.refresh(obj); return obj
@app.put("/api/news/{item_id}", response_model=schemas.NewsOut)
def update_news(item_id: int,data: schemas.NewsIn,db: Session=Depends(get_db),_: models.AdminUser=Depends(current_admin)):
    obj=db.get(models.NewsArticle,item_id)
    if not obj: raise HTTPException(404,"Article not found")
    for k,v in data.model_dump().items(): setattr(obj,k,v)
    db.commit(); db.refresh(obj); return obj
@app.delete("/api/news/{item_id}")
def delete_news(item_id: int,db: Session=Depends(get_db),_: models.AdminUser=Depends(current_admin)):
    obj=db.get(models.NewsArticle,item_id)
    if not obj: raise HTTPException(404,"Article not found")
    db.delete(obj); db.commit(); return {"deleted":True}
@app.get("/api/dashboard")
def dashboard(db: Session=Depends(get_db),_: models.AdminUser=Depends(current_admin)):
    return {"competitions":db.query(models.Competition).count(),"clubs":db.query(models.Club).count(),"players":db.query(models.Player).count(),"matches":db.query(models.Match).count(),"played":db.query(models.Match).filter_by(status="Played").count(),"live":db.query(models.Match).filter_by(status="Live").count(),"upcoming":db.query(models.Match).filter(models.Match.status=="Scheduled",models.Match.kickoff>=datetime.utcnow()).count(),"unverified_clubs":db.query(models.Club).filter_by(verified=False).count()}
