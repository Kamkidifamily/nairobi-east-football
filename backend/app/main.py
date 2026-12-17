import os, uuid
import json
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
@app.get(
    "/api/competitions/{competition_id}/clubs",
    response_model=list[schemas.CompetitionClubOut],
)
def competition_clubs(competition_id: int, db: Session = Depends(get_db)):
    if not db.get(models.Competition, competition_id):
        raise HTTPException(404, "Competition not found")

    rows = (
        db.query(models.CompetitionEntry)
        .options(
            joinedload(models.CompetitionEntry.club),
            joinedload(models.CompetitionEntry.group),
        )
        .filter_by(competition_id=competition_id)
        .all()
    )

    return [
        {
            **schemas.ClubOut.model_validate(entry.club).model_dump(),
            "group_id": entry.group_id,
            "group_name": entry.group.name if entry.group else None,
        }
        for entry in rows
    ]


def ensure_group_changes_allowed(competition_id: int, db: Session):
    played_match = db.query(models.Match).filter(
        models.Match.competition_id == competition_id,
        models.Match.status == "Played",
    ).first()

    if played_match:
        raise HTTPException(
            409,
            "Competition groups cannot be created or changed after a match has been played."
        )


@app.get(
    "/api/competitions/{competition_id}/groups",
    response_model=list[schemas.CompetitionGroupOut],
)
def competition_groups(
    competition_id: int,
    db: Session = Depends(get_db),
):
    if not db.get(models.Competition, competition_id):
        raise HTTPException(404, "Competition not found")

    return (
        db.query(models.CompetitionGroup)
        .filter_by(competition_id=competition_id)
        .order_by(models.CompetitionGroup.sort_order, models.CompetitionGroup.name)
        .all()
    )


@app.post(
    "/api/competitions/{competition_id}/groups",
    response_model=schemas.CompetitionGroupOut,
)
def create_competition_group(
    competition_id: int,
    data: schemas.CompetitionGroupIn,
    db: Session = Depends(get_db),
    admin: models.AdminUser = Depends(current_admin),
):
    competition = db.get(models.Competition, competition_id)
    if not competition:
        raise HTTPException(404, "Competition not found")

    ensure_group_changes_allowed(competition_id, db)

    name = data.name.strip()
    if not name:
        raise HTTPException(400, "Group name cannot be empty")

    existing = db.query(models.CompetitionGroup).filter_by(
        competition_id=competition_id,
        name=name,
    ).first()

    if existing:
        raise HTTPException(409, "A group with this name already exists")

    group = models.CompetitionGroup(
        competition_id=competition_id,
        name=name,
        sort_order=data.sort_order,
    )

    try:
        db.add(group)
        db.flush()

        write_audit_log(
            db,
            admin,
            "CompetitionGroup",
            group.id,
            "GroupCreated",
            new_values={
                "competition_id": competition_id,
                "name": name,
                "sort_order": data.sort_order,
            },
        )

        db.commit()
        db.refresh(group)
        return group

    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A group with this name already exists")


@app.put(
    "/api/competitions/{competition_id}/clubs/{club_id}/group",
)
def assign_competition_group(
    competition_id: int,
    club_id: int,
    data: schemas.CompetitionGroupAssignmentIn,
    db: Session = Depends(get_db),
    admin: models.AdminUser = Depends(current_admin),
):
    if not db.get(models.Competition, competition_id):
        raise HTTPException(404, "Competition not found")

    ensure_group_changes_allowed(competition_id, db)

    entry = db.query(models.CompetitionEntry).filter_by(
        competition_id=competition_id,
        club_id=club_id,
    ).first()

    if not entry:
        raise HTTPException(404, "Club is not registered in this competition")

    if data.group_id is not None:
        group = db.get(models.CompetitionGroup, data.group_id)

        if not group or group.competition_id != competition_id:
            raise HTTPException(
                400,
                "The selected group does not belong to this competition",
            )

    old_group_id = entry.group_id

    if old_group_id == data.group_id:
        return {
            "updated": False,
            "competition_id": competition_id,
            "club_id": club_id,
            "group_id": entry.group_id,
        }

    # Existing fixtures must not end up with clubs in different groups.
    if data.group_id is not None:
        existing_matches = (
            db.query(models.Match)
            .filter(
                models.Match.competition_id == competition_id,
                models.Match.home_club_id == club_id,
            )
            .all()
        )
        existing_matches += (
            db.query(models.Match)
            .filter(
                models.Match.competition_id == competition_id,
                models.Match.away_club_id == club_id,
            )
            .all()
        )

        for match in existing_matches:
            opponent_id = (
                match.away_club_id
                if match.home_club_id == club_id
                else match.home_club_id
            )
            opponent_entry = db.query(models.CompetitionEntry).filter_by(
                competition_id=competition_id,
                club_id=opponent_id,
            ).first()

            if (
                opponent_entry
                and opponent_entry.group_id is not None
                and opponent_entry.group_id != data.group_id
            ):
                raise HTTPException(
                    409,
                    "This club has an existing fixture against a club in another group. "
                    "Both clubs must remain in the same group.",
                )

    entry.group_id = data.group_id

    write_audit_log(
        db,
        admin,
        "CompetitionEntry",
        entry.id,
        "GroupAssignmentChanged",
        old_values={"group_id": old_group_id},
        new_values={"group_id": data.group_id},
    )

    db.commit()

    return {
        "updated": True,
        "competition_id": competition_id,
        "club_id": club_id,
        "group_id": entry.group_id,
    }


@app.delete("/api/competitions/{competition_id}/groups/{group_id}")
def delete_competition_group(
    competition_id: int,
    group_id: int,
    db: Session = Depends(get_db),
    admin: models.AdminUser = Depends(current_admin),
):
    group = db.get(models.CompetitionGroup, group_id)

    if not group or group.competition_id != competition_id:
        raise HTTPException(404, "Competition group not found")

    ensure_group_changes_allowed(competition_id, db)

    assigned_entries = db.query(models.CompetitionEntry).filter_by(
        group_id=group_id,
    ).count()

    if assigned_entries:
        raise HTTPException(
            409,
            "Move or unassign all clubs before deleting this group",
        )

    write_audit_log(
        db,
        admin,
        "CompetitionGroup",
        group.id,
        "GroupDeleted",
        old_values={
            "competition_id": competition_id,
            "name": group.name,
            "sort_order": group.sort_order,
        },
    )

    db.delete(group)
    db.commit()

    return {"deleted": True}

def write_audit_log(
    db,
    admin,
    entity_type,
    entity_id,
    action,
    old_values=None,
    new_values=None
):
    """Record an administrator action in the audit trail."""
    db.add(models.AuditLog(
        admin_id=admin.id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        old_values=json.dumps(old_values or {}, default=str),
        new_values=json.dumps(new_values or {}, default=str),
    ))


@app.get("/api/players", response_model=list[schemas.PlayerOut])
def players(
    club_id: int | None = None,
    season: str | None = None,
    db: Session = Depends(get_db)
):
    q = db.query(models.Player)

    if club_id is not None:
        q = q.filter_by(club_id=club_id)

    if season:
        q = q.filter_by(season=season)

    return q.order_by(models.Player.full_name).all()


@app.post("/api/players", response_model=schemas.PlayerOut)
def add_player(
    data: schemas.PlayerIn,
    db: Session = Depends(get_db),
    admin: models.AdminUser = Depends(current_admin)
):
    if not db.get(models.Club, data.club_id):
        raise HTTPException(404, "Club not found")

    obj = models.Player(
        club_id=data.club_id,
        full_name=data.full_name.strip(),
        shirt_number=data.shirt_number,
        position=data.position,
        photo_url=data.photo_url,
        registration_status="Pending",
        season=data.season,
    )

    try:
        db.add(obj)
        db.flush()

        registration = models.PlayerRegistration(
            player_id=obj.id,
            club_id=data.club_id,
            season=data.season,
            shirt_number=data.shirt_number,
            status="Pending",
            registration_date=datetime.utcnow(),
            notes="Initial player registration submitted.",
        )

        db.add(registration)
        db.flush()

        write_audit_log(
            db,
            admin,
            "PlayerRegistration",
            registration.id,
            "RegistrationSubmitted",
            new_values={
                "player_id": obj.id,
                "club_id": data.club_id,
                "season": data.season,
                "status": "Pending",
            },
        )

        db.commit()
        db.refresh(obj)
        return obj

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "A registration for this player, club and season already exists."
        )


@app.put("/api/players/{player_id}", response_model=schemas.PlayerOut)
def update_player(
    player_id: int,
    data: schemas.PlayerIn,
    db: Session = Depends(get_db),
    admin: models.AdminUser = Depends(current_admin)
):
    obj = db.get(models.Player, player_id)

    if not obj:
        raise HTTPException(404, "Player not found")

    if data.club_id != obj.club_id:
        raise HTTPException(
            409,
            "A player's club cannot be changed directly. Use the transfer process."
        )

    if data.season != obj.season:
        raise HTTPException(
            409,
            "A player's season cannot be changed directly. Use the registration process."
        )

    old_values = {
        "full_name": obj.full_name,
        "shirt_number": obj.shirt_number,
        "position": obj.position,
        "photo_url": obj.photo_url,
    }

    if data.shirt_number != obj.shirt_number:
        registration = (
            db.query(models.PlayerRegistration)
            .filter_by(
                player_id=obj.id,
                club_id=obj.club_id,
                season=obj.season,
                status="Pending",
            )
            .first()
        )

        if not registration:
            raise HTTPException(
                409,
                "Shirt numbers on approved registrations must be changed "
                "through an authorised registration amendment."
            )

        registration.shirt_number = data.shirt_number

    obj.full_name = data.full_name.strip()
    obj.shirt_number = data.shirt_number
    obj.position = data.position
    obj.photo_url = data.photo_url

    new_values = {
        "full_name": obj.full_name,
        "shirt_number": obj.shirt_number,
        "position": obj.position,
        "photo_url": obj.photo_url,
    }

    write_audit_log(
        db,
        admin,
        "Player",
        obj.id,
        "PlayerProfileUpdated",
        old_values=old_values,
        new_values=new_values,
    )

    db.commit()
    db.refresh(obj)
    return obj


@app.delete("/api/players/{player_id}")
def delete_player(
    player_id: int,
    db: Session = Depends(get_db),
    _: models.AdminUser = Depends(current_admin)
):
    obj = db.get(models.Player, player_id)

    if not obj:
        raise HTTPException(404, "Player not found")

    raise HTTPException(
        409,
        "Players cannot be permanently deleted because registration and "
        "match history must be preserved. Release the player's registration instead."
    )
@app.get(
    "/api/registrations",
    response_model=list[schemas.PlayerRegistrationOut]
)
def list_registrations(
    player_id: int | None = None,
    club_id: int | None = None,
    season: str | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
    _: models.AdminUser = Depends(current_admin)
):
    q = db.query(models.PlayerRegistration)

    if player_id is not None:
        q = q.filter_by(player_id=player_id)

    if club_id is not None:
        q = q.filter_by(club_id=club_id)

    if season:
        q = q.filter_by(season=season)

    if status:
        q = q.filter_by(status=status)

    return q.order_by(models.PlayerRegistration.id.desc()).all()


@app.post(
    "/api/registrations/{registration_id}/approve",
    response_model=schemas.PlayerRegistrationOut
)
def approve_registration(
    registration_id: int,
    data: schemas.PlayerRegistrationDecisionIn,
    db: Session = Depends(get_db),
    admin: models.AdminUser = Depends(current_admin)
):
    registration = db.get(models.PlayerRegistration, registration_id)

    if not registration:
        raise HTTPException(404, "Registration not found")

    if registration.status != "Pending":
        raise HTTPException(409, "Only pending registrations can be approved")

    player = db.get(models.Player, registration.player_id)

    if not player:
        raise HTTPException(404, "Player not found")

    approved = (
        db.query(models.PlayerRegistration)
        .filter(
            models.PlayerRegistration.player_id == player.id,
            models.PlayerRegistration.season == registration.season,
            models.PlayerRegistration.status == "Approved",
            models.PlayerRegistration.id != registration.id,
        )
        .all()
    )

    previous_registration = None

    if registration.transfer_from_club_id is not None:
        previous_registration = next(
            (
                item for item in approved
                if item.club_id == registration.transfer_from_club_id
            ),
            None
        )

        if not previous_registration:
            raise HTTPException(
                409,
                "The player's previous approved registration could not be found. "
                "The transfer cannot be approved."
            )

        if (
            player.club_id != previous_registration.club_id
            or player.season != previous_registration.season
        ):
            raise HTTPException(
                409,
                "The player's current club or season does not match the "
                "previous registration."
            )

        if len(approved) != 1:
            raise HTTPException(
                409,
                "Conflicting approved registrations exist. Resolve them first."
            )

    elif approved:
        raise HTTPException(
            409,
            "This player already has an approved registration for this season."
        )

    if registration.shirt_number is not None:
        duplicate_shirt = (
            db.query(models.PlayerRegistration)
            .filter(
                models.PlayerRegistration.club_id == registration.club_id,
                models.PlayerRegistration.season == registration.season,
                models.PlayerRegistration.shirt_number == registration.shirt_number,
                models.PlayerRegistration.status == "Approved",
                models.PlayerRegistration.player_id != player.id,
            )
            .first()
        )

        if duplicate_shirt:
            raise HTTPException(
                409,
                "This shirt number is already assigned to another approved "
                "player at this club for this season."
            )

    now = datetime.utcnow()

    if previous_registration:
        previous_registration.status = "Released"
        previous_registration.release_date = now
        previous_registration.notes = (
            (previous_registration.notes or "")
            + "\nReleased following approved transfer."
        )

    registration.status = "Approved"
    registration.approval_date = now

    if data.notes:
        registration.notes = (
            (registration.notes or "") + "\n" + data.notes
        ).strip()

    player.club_id = registration.club_id
    player.season = registration.season
    player.shirt_number = registration.shirt_number
    player.registration_status = "Active"

    write_audit_log(
        db,
        admin,
        "PlayerRegistration",
        registration.id,
        "RegistrationApproved",
        old_values={
            "status": "Pending",
            "club_id": previous_registration.club_id
            if previous_registration else None,
        },
        new_values={
            "status": "Approved",
            "club_id": registration.club_id,
            "season": registration.season,
            "transfer": previous_registration is not None,
        },
    )

    db.commit()
    db.refresh(registration)
    return registration


@app.post(
    "/api/registrations/{registration_id}/reject",
    response_model=schemas.PlayerRegistrationOut
)
def reject_registration(
    registration_id: int,
    data: schemas.PlayerRegistrationDecisionIn,
    db: Session = Depends(get_db),
    admin: models.AdminUser = Depends(current_admin)
):
    registration = db.get(models.PlayerRegistration, registration_id)

    if not registration:
        raise HTTPException(404, "Registration not found")

    if registration.status != "Pending":
        raise HTTPException(409, "Only pending registrations can be rejected")

    player = db.get(models.Player, registration.player_id)

    if not player:
        raise HTTPException(404, "Player not found")

    registration.status = "Rejected"

    if data.notes:
        registration.notes = (
            (registration.notes or "") + "\nRejection: " + data.notes
        ).strip()

    other_approved = (
        db.query(models.PlayerRegistration)
        .filter_by(
            player_id=player.id,
            season=registration.season,
            status="Approved",
        )
        .first()
    )

    if (
        not other_approved
        and player.club_id == registration.club_id
        and player.season == registration.season
    ):
        player.registration_status = "Rejected"

    write_audit_log(
        db,
        admin,
        "PlayerRegistration",
        registration.id,
        "RegistrationRejected",
        old_values={"status": "Pending"},
        new_values={
            "status": "Rejected",
            "notes": data.notes,
        },
    )

    db.commit()
    db.refresh(registration)
    return registration


@app.post(
    "/api/registrations/{registration_id}/release",
    response_model=schemas.PlayerRegistrationOut
)
def release_registration(
    registration_id: int,
    data: schemas.PlayerRegistrationDecisionIn,
    db: Session = Depends(get_db),
    admin: models.AdminUser = Depends(current_admin)
):
    registration = db.get(models.PlayerRegistration, registration_id)

    if not registration:
        raise HTTPException(404, "Registration not found")

    if registration.status != "Approved":
        raise HTTPException(
            409,
            "Only approved registrations can be released."
        )

    player = db.get(models.Player, registration.player_id)

    if not player:
        raise HTTPException(404, "Player not found")

    registration.status = "Released"
    registration.release_date = datetime.utcnow()

    if data.notes:
        registration.notes = (
            (registration.notes or "") + "\nRelease: " + data.notes
        ).strip()

    if (
        player.club_id == registration.club_id
        and player.season == registration.season
    ):
        player.registration_status = "Released"

    write_audit_log(
        db,
        admin,
        "PlayerRegistration",
        registration.id,
        "RegistrationReleased",
        old_values={"status": "Approved"},
        new_values={
            "status": "Released",
            "club_id": registration.club_id,
            "season": registration.season,
            "notes": data.notes,
        },
    )

    db.commit()
    db.refresh(registration)
    return registration


@app.post(
    "/api/players/{player_id}/transfer",
    response_model=schemas.PlayerRegistrationOut
)
def request_player_transfer(
    player_id: int,
    data: schemas.PlayerTransferIn,
    db: Session = Depends(get_db),
    admin: models.AdminUser = Depends(current_admin)
):
    player = db.get(models.Player, player_id)

    if not player:
        raise HTTPException(404, "Player not found")

    new_club = db.get(models.Club, data.new_club_id)

    if not new_club:
        raise HTTPException(404, "Destination club not found")

    if data.season != player.season:
        raise HTTPException(
            400,
            "Transfers must use the player's current season. "
            "Season changes require a separate registration process."
        )

    pending_transfer = (
        db.query(models.PlayerRegistration)
        .filter_by(
            player_id=player.id,
            season=data.season,
            status="Pending",
        )
        .first()
    )

    if pending_transfer:
        raise HTTPException(
            409,
            "The player already has a pending registration for this season."
        )

    if data.new_club_id == player.club_id:
        raise HTTPException(
            400,
            "The destination club is already the player's current club."
        )

    current_registrations = (
        db.query(models.PlayerRegistration)
        .filter_by(
            player_id=player.id,
            club_id=player.club_id,
            season=player.season,
            status="Approved",
        )
        .all()
    )

    if not current_registrations:
        raise HTTPException(
            409,
            "The player does not have a current approved registration to transfer."
        )

    if len(current_registrations) != 1:
        raise HTTPException(
            409,
            "Conflicting current approved registrations exist. "
            "Resolve the registration history before requesting a transfer."
        )

    current_registration = current_registrations[0]

    registration = models.PlayerRegistration(
        player_id=player.id,
        club_id=data.new_club_id,
        season=data.season,
        shirt_number=data.shirt_number,
        status="Pending",
        registration_date=datetime.utcnow(),
        transfer_from_club_id=player.club_id,
        notes=data.notes or "Transfer registration submitted.",
    )

    try:
        db.add(registration)
        db.flush()

        write_audit_log(
            db,
            admin,
            "PlayerRegistration",
            registration.id,
            "TransferRequested",
            old_values={
                "club_id": player.club_id,
                "season": player.season,
            },
            new_values={
                "club_id": data.new_club_id,
                "season": data.season,
                "status": "Pending",
            },
        )

        db.commit()
        db.refresh(registration)
        return registration

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "A registration for this player, club and season already exists."
        )

@app.get("/api/matches")
def matches(db: Session=Depends(get_db), competition_id: int|None=None, status: str|None=None, limit: int=Query(100,le=500)):
    q=db.query(models.Match).options(joinedload(models.Match.home_club),joinedload(models.Match.away_club),joinedload(models.Match.competition))
    if competition_id: q=q.filter_by(competition_id=competition_id)
    if status: q=q.filter(models.Match.status==status)
    rows=q.order_by(models.Match.kickoff.desc()).limit(limit).all()
    return [{"id":m.id,"competition_id":m.competition_id,"competition":m.competition.name,"zone":m.competition.zone,"home_club_id":m.home_club_id,"away_club_id":m.away_club_id,"home":m.home_club.name,"away":m.away_club.name,"home_badge":m.home_club.badge_url,"away_badge":m.away_club.badge_url,"kickoff":m.kickoff.isoformat(),"venue":m.venue,"status":m.status,"home_score":m.home_score,"away_score":m.away_score,"round_name":m.round_name,"notes":m.notes} for m in rows]
def validate_match(data, db):
    if data.home_club_id == data.away_club_id:
        raise HTTPException(400, "A club cannot play itself")

    competition = db.get(models.Competition, data.competition_id)
    if not competition:
        raise HTTPException(404, "Competition not found")

    entries = {}

    for cid in [data.home_club_id, data.away_club_id]:
        if not db.get(models.Club, cid):
            raise HTTPException(404, "Club not found")

        entry = db.query(models.CompetitionEntry).filter_by(
            competition_id=data.competition_id,
            club_id=cid
        ).first()

        if not entry:
            raise HTTPException(
                400,
                f"Club {cid} is not registered in this competition"
            )

        entries[cid] = entry

    has_groups = db.query(models.CompetitionGroup).filter_by(
        competition_id=data.competition_id
    ).first() is not None

    if has_groups:
        home_entry = entries[data.home_club_id]
        away_entry = entries[data.away_club_id]

        if home_entry.group_id is None or away_entry.group_id is None:
            raise HTTPException(
                400,
                "Both clubs must be assigned to a competition group before they can play",
            )

        if home_entry.group_id != away_entry.group_id:
            raise HTTPException(
                400,
                "Clubs from different competition groups cannot play each other in the group stage",
            )
@app.post("/api/matches", response_model=schemas.MatchOut)
async def add_match(data: schemas.MatchIn, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    validate_match(data,db); obj=models.Match(**data.model_dump()); db.add(obj); db.commit(); db.refresh(obj); await live.broadcast({"type":"match_created","match_id":obj.id}); return obj
@app.put("/api/matches/{item_id}", response_model=schemas.MatchOut)
async def update_match(item_id: int, data: schemas.MatchIn, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=db.get(models.Match,item_id)
    if not obj: raise HTTPException(404,"Match not found")
    validate_match(data,db)
    football_live.protect_manual_edit(db, item_id)
    for k,v in data.model_dump().items(): setattr(obj,k,v)
    db.commit(); db.refresh(obj); await live.broadcast({"type":"match_updated","match_id":obj.id}); return obj
@app.delete("/api/matches/{item_id}")
def delete_match(item_id: int, db: Session=Depends(get_db), _: models.AdminUser=Depends(current_admin)):
    obj=db.get(models.Match,item_id)
    if not obj: raise HTTPException(404,"Match not found")
    football_live.protect_manual_edit(db, item_id, deleting=True)
    db.delete(obj); db.commit(); return {"deleted":True}

@app.get("/api/matches/{match_id}/events", response_model=list[schemas.MatchEventOut])
def match_events(match_id: int, db: Session=Depends(get_db)):
    if not db.get(models.Match,match_id): raise HTTPException(404,"Match not found")
    return db.query(models.MatchEvent).filter_by(match_id=match_id).order_by(models.MatchEvent.minute,models.MatchEvent.id).all()
def get_approved_player_registration(player_id, competition, participating_clubs, db):
    """Return the player's approved registration for this competition season."""

    registrations = (
        db.query(models.PlayerRegistration)
        .filter_by(
            player_id=player_id,
            season=competition.season,
            status="Approved",
        )
        .all()
    )

    eligible = [
        registration
        for registration in registrations
        if registration.club_id in participating_clubs
    ]

    if not eligible:
        raise HTTPException(
            400,
            "Player does not have an approved registration with either "
            "team in this competition season"
        )

    if len(eligible) > 1:
        raise HTTPException(
            400,
            "Player has multiple approved registrations with teams in this match. "
            "Resolve the registration conflict first."
        )

    return eligible[0]


@app.post("/api/matches/{match_id}/events", response_model=schemas.MatchEventOut)
async def add_match_event(
    match_id: int,
    data: schemas.MatchEventIn,
    db: Session = Depends(get_db),
    _: models.AdminUser = Depends(current_admin)
):
    match = db.get(models.Match, match_id)

    if not match:
        raise HTTPException(404, "Match not found")

    competition = db.get(models.Competition, match.competition_id)

    if not competition:
        raise HTTPException(404, "Competition not found")

    allowed = {
        "Goal", "Own goal", "Yellow card", "Red card",
        "Substitution", "Penalty missed", "Half-time",
        "Full-time", "Note"
    }

    if data.event_type not in allowed:
        raise HTTPException(422, "Unsupported match event type")

    participating_clubs = {
        match.home_club_id,
        match.away_club_id
    }

    event_club_id = data.club_id
    player_registration = None
    related_registration = None

    if event_club_id is not None and event_club_id not in participating_clubs:
        raise HTTPException(
            400,
            "Event club must be one of the teams in this match"
        )

    if data.player_id is not None:
        player = db.get(models.Player, data.player_id)

        if not player:
            raise HTTPException(404, "Player not found")

        player_registration = get_approved_player_registration(
            player.id,
            competition,
            participating_clubs,
            db
        )

        registered_club_id = player_registration.club_id

        if event_club_id is not None and event_club_id != registered_club_id:
            raise HTTPException(
                400,
                "Selected event club does not match the player's approved registration"
            )

        if event_club_id is None:
            event_club_id = registered_club_id

    if data.related_player_id is not None:
        related_player = db.get(models.Player, data.related_player_id)

        if not related_player:
            raise HTTPException(404, "Related player not found")

        related_registration = get_approved_player_registration(
            related_player.id,
            competition,
            participating_clubs,
            db
        )

    if data.event_type == "Substitution":
        if not player_registration or not related_registration:
            raise HTTPException(
                400,
                "A substitution requires two players with approved registrations"
            )

        if player_registration.club_id != related_registration.club_id:
            raise HTTPException(
                400,
                "A substitution must involve players registered to the same team"
            )

        if event_club_id != player_registration.club_id:
            raise HTTPException(
                400,
                "Substitution team does not match the players' registrations"
            )

    event_data = data.model_dump()
    event_data["club_id"] = event_club_id

    event = models.MatchEvent(
        match_id=match_id,
        **event_data
    )

    db.add(event)

    if data.event_type in ["Goal", "Own goal"]:
        if event_club_id is None:
            raise HTTPException(
                400,
                "A goal event must identify the team credited with the goal "
                "or the team responsible for the own goal"
            )

        home_side = event_club_id == match.home_club_id

        if data.event_type == "Goal":
            if home_side:
                match.home_score = (match.home_score or 0) + 1
            else:
                match.away_score = (match.away_score or 0) + 1
        else:
            if home_side:
                match.away_score = (match.away_score or 0) + 1
            else:
                match.home_score = (match.home_score or 0) + 1

        match.status = "Live"

    if data.event_type == "Half-time":
        match.status = "Half-time"

    if data.event_type == "Full-time":
        match.status = "Played"

    db.commit()
    db.refresh(event)

    await live.broadcast({
        "type": "match_event",
        "match_id": match_id,
        "event_type": data.event_type,
        "home_score": match.home_score,
        "away_score": match.away_score,
        "status": match.status
    })

    return event
@app.delete("/api/matches/{match_id}/events/{event_id}")
async def delete_match_event(match_id: int,event_id: int,db: Session=Depends(get_db),_: models.AdminUser=Depends(current_admin)):
    event=db.query(models.MatchEvent).filter_by(id=event_id,match_id=match_id).first()
    if not event: raise HTTPException(404,"Match event not found")
    match=db.get(models.Match,match_id)
    # Score correction is deliberately not guessed when deleting goal events; administrator must correct score in match edit.
    db.delete(event); db.commit(); await live.broadcast({"type":"match_event_deleted","match_id":match_id}); return {"deleted":True,"score_correction":"Review and correct the match score manually if the deleted event was a goal."}

@app.get("/api/standings/{competition_id}")
@app.get("/api/standings/{competition_id}")
def standings(competition_id: int, db: Session = Depends(get_db)):
    comp = db.get(models.Competition, competition_id)

    if not comp:
        raise HTTPException(404, "Competition not found")

    entries = (
        db.query(models.CompetitionEntry)
        .options(joinedload(models.CompetitionEntry.club))
        .filter_by(competition_id=competition_id)
        .all()
    )

    stats = {
        entry.club_id: {
            "club_id": entry.club_id,
            "club": entry.club.name,
            "played": 0,
            "won": 0,
            "drawn": 0,
            "lost": 0,
            "gf": 0,
            "ga": 0,
            "gd": 0,
            "points": 0,
            "form": []
        }
        for entry in entries
    }

    registered_club_ids = set(stats.keys())

    games = (
        db.query(models.Match)
        .filter_by(
            competition_id=competition_id,
            status="Played"
        )
        .order_by(models.Match.kickoff)
        .all()
    )

    for match in games:
        if match.home_score is None or match.away_score is None:
            continue

        # Never include a club that is not registered in this competition.
        if (
            match.home_club_id not in registered_club_ids
            or match.away_club_id not in registered_club_ids
        ):
            continue

        home = stats[match.home_club_id]
        away = stats[match.away_club_id]

        home["played"] += 1
        away["played"] += 1

        home["gf"] += match.home_score
        home["ga"] += match.away_score

        away["gf"] += match.away_score
        away["ga"] += match.home_score

        if match.home_score > match.away_score:
            home["won"] += 1
            home["points"] += 3
            away["lost"] += 1

            home["form"].append("W")
            away["form"].append("L")

        elif match.home_score < match.away_score:
            away["won"] += 1
            away["points"] += 3
            home["lost"] += 1

            home["form"].append("L")
            away["form"].append("W")

        else:
            home["drawn"] += 1
            away["drawn"] += 1

            home["points"] += 1
            away["points"] += 1

            home["form"].append("D")
            away["form"].append("D")

    result = list(stats.values())

    for row in result:
        row["gd"] = row["gf"] - row["ga"]
        row["form"] = row["form"][-5:]

    result.sort(
        key=lambda row: (
            -row["points"],
            -row["gd"],
            -row["gf"],
            row["club"].lower()
        )
    )

    for position, row in enumerate(result, start=1):
        row["position"] = position

    return {
        "competition": comp.name,
        "season": comp.season,
        "zone": comp.zone,
        "standings": result,
        "note": (
            "Calculated from completed matches between clubs "
            "registered in this competition."
        )
    }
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


def calculate_club_profile_standings(
    competition_id: int,
    db: Session,
    group_id: int | None = None,
):
    entries_query = db.query(models.CompetitionEntry).filter_by(
        competition_id=competition_id
    )

    if group_id is not None:
        entries_query = entries_query.filter_by(group_id=group_id)

    entries = entries_query.all()

    stats = {
        entry.club_id: {
            "club_id": entry.club_id,
            "club": db.get(models.Club, entry.club_id).name,
            "played": 0,
            "won": 0,
            "drawn": 0,
            "lost": 0,
            "gf": 0,
            "ga": 0,
            "gd": 0,
            "points": 0,
            "form": [],
        }
        for entry in entries
        if db.get(models.Club, entry.club_id) is not None
    }

    club_ids = set(stats)

    games = (
        db.query(models.Match)
        .filter_by(competition_id=competition_id, status="Played")
        .order_by(models.Match.kickoff)
        .all()
    )

    for match in games:
        if (
            match.home_score is None
            or match.away_score is None
            or match.home_club_id not in club_ids
            or match.away_club_id not in club_ids
        ):
            continue

        home = stats[match.home_club_id]
        away = stats[match.away_club_id]

        home["played"] += 1
        away["played"] += 1
        home["gf"] += match.home_score
        home["ga"] += match.away_score
        away["gf"] += match.away_score
        away["ga"] += match.home_score

        if match.home_score > match.away_score:
            home["won"] += 1
            home["points"] += 3
            away["lost"] += 1
            home["form"].append("W")
            away["form"].append("L")
        elif match.home_score < match.away_score:
            away["won"] += 1
            away["points"] += 3
            home["lost"] += 1
            home["form"].append("L")
            away["form"].append("W")
        else:
            home["drawn"] += 1
            away["drawn"] += 1
            home["points"] += 1
            away["points"] += 1
            home["form"].append("D")
            away["form"].append("D")

    result = list(stats.values())

    for row in result:
        row["gd"] = row["gf"] - row["ga"]
        row["form"] = row["form"][-5:]

    result.sort(
        key=lambda row: (
            -row["points"],
            -row["gd"],
            -row["gf"],
            row["club"].lower(),
        )
    )

    for position, row in enumerate(result, start=1):
        row["position"] = position

    return result


def player_was_registered_for_match(
    player_id: int | None,
    club_id: int,
    season: str,
    kickoff: datetime,
    db: Session,
) -> bool:
    if player_id is None:
        return False

    registrations = (
        db.query(models.PlayerRegistration)
        .filter_by(
            player_id=player_id,
            club_id=club_id,
            season=season,
        )
        .all()
    )

    return any(
        registration.status in ("Approved", "Released")
        and (
            registration.approval_date is None
            or registration.approval_date <= kickoff
        )
        and (
            registration.release_date is None
            or registration.release_date >= kickoff
        )
        for registration in registrations
    )




# ---------------------------------------------------------------------
# CLUB PREFERRED LINE-UP API
# ---------------------------------------------------------------------

LINEUP_FORMATIONS = {
    "4-3-3": {
        "GK": "Goalkeeper", "LB": "Left Back",
        "LCB": "Left Centre Back", "RCB": "Right Centre Back",
        "RB": "Right Back", "LCM": "Left Centre Midfield",
        "CM": "Centre Midfield", "RCM": "Right Centre Midfield",
        "LW": "Left Wing", "ST": "Striker", "RW": "Right Wing",
    },
    "4-4-2": {
        "GK": "Goalkeeper", "LB": "Left Back",
        "LCB": "Left Centre Back", "RCB": "Right Centre Back",
        "RB": "Right Back", "LM": "Left Midfield",
        "LCM": "Left Centre Midfield", "RCM": "Right Centre Midfield",
        "RM": "Right Midfield", "LST": "Left Striker",
        "RST": "Right Striker",
    },
    "4-2-3-1": {
        "GK": "Goalkeeper", "LB": "Left Back",
        "LCB": "Left Centre Back", "RCB": "Right Centre Back",
        "RB": "Right Back", "LDM": "Left Defensive Midfield",
        "RDM": "Right Defensive Midfield", "LW": "Left Wing",
        "CAM": "Attacking Midfield", "RW": "Right Wing",
        "ST": "Striker",
    },
    "3-5-2": {
        "GK": "Goalkeeper", "LCB": "Left Centre Back",
        "CB": "Centre Back", "RCB": "Right Centre Back",
        "LWB": "Left Wing Back", "LCM": "Left Centre Midfield",
        "CM": "Centre Midfield", "RCM": "Right Centre Midfield",
        "RWB": "Right Wing Back", "LST": "Left Striker",
        "RST": "Right Striker",
    },
}


def _serialize_club_lineup(db, lineup):
    assignments = (
        db.query(models.ClubLineupPlayer)
        .filter_by(lineup_id=lineup.id)
        .order_by(models.ClubLineupPlayer.sort_order)
        .all()
    )

    published_players = []

    for assignment in assignments:
        registration = (
            db.query(models.PlayerRegistration)
            .filter_by(
                player_id=assignment.player_id,
                club_id=lineup.club_id,
                season=lineup.season,
                status="Approved",
            )
            .first()
        )

        player = db.get(models.Player, assignment.player_id)

        if registration is None or player is None:
            return {
                "club_id": lineup.club_id,
                "season": lineup.season,
                "formation": lineup.formation,
                "valid": False,
                "players": [],
                "updated_at": lineup.updated_at,
                "message": (
                    "This preferred line-up needs updating because one "
                    "or more players no longer have approved registrations."
                ),
            }

        published_players.append({
            "player_id": player.id,
            "full_name": player.full_name,
            "shirt_number": registration.shirt_number,
            "position": player.position,
            "photo_url": player.photo_url,
            "slot": assignment.slot,
            "position_label": assignment.position_label,
            "sort_order": assignment.sort_order,
        })

    complete = len(published_players) == 11

    return {
        "club_id": lineup.club_id,
        "season": lineup.season,
        "formation": lineup.formation,
        "valid": complete,
        "players": published_players if complete else [],
        "updated_at": lineup.updated_at,
        "message": None if complete else "This preferred line-up is incomplete.",
    }


def _get_public_club_lineup(db, club_id, season=None):
    query = db.query(models.ClubLineup).filter_by(club_id=club_id)

    if season:
        query = query.filter_by(season=season)

    lineup = (
        query.order_by(
            models.ClubLineup.updated_at.desc(),
            models.ClubLineup.id.desc(),
        ).first()
    )

    if lineup is None:
        return {
            "club_id": club_id,
            "season": season,
            "formation": None,
            "valid": False,
            "players": [],
            "updated_at": None,
            "message": "No preferred line-up has been saved.",
        }

    return _serialize_club_lineup(db, lineup)


@app.get("/api/clubs/{club_id}/lineup")
def get_club_lineup(
    club_id: int,
    season: str | None = Query(None),
    db: Session = Depends(get_db),
):
    if not db.get(models.Club, club_id):
        raise HTTPException(404, "Club not found")

    return _get_public_club_lineup(db, club_id, season)


@app.put("/api/clubs/{club_id}/lineup")
def save_club_lineup(
    club_id: int,
    data: schemas.ClubLineupIn,
    db: Session = Depends(get_db),
    admin: models.AdminUser = Depends(current_admin),
):
    if not db.get(models.Club, club_id):
        raise HTTPException(404, "Club not found")

    expected_slots = LINEUP_FORMATIONS.get(data.formation)

    if expected_slots is None:
        raise HTTPException(422, "Unsupported formation")

    submitted_slots = [item.slot for item in data.players]
    submitted_players = [item.player_id for item in data.players]

    if len(set(submitted_slots)) != 11:
        raise HTTPException(422, "Every starting position must be unique")

    if len(set(submitted_players)) != 11:
        raise HTTPException(422, "A player can only occupy one position")

    if set(submitted_slots) != set(expected_slots):
        raise HTTPException(
            422,
            "The selected formation requires exactly these positions: "
            + ", ".join(expected_slots.keys()),
        )

    for item in data.players:
        registration = (
            db.query(models.PlayerRegistration)
            .filter_by(
                player_id=item.player_id,
                club_id=club_id,
                season=data.season,
                status="Approved",
            )
            .first()
        )

        if registration is None:
            raise HTTPException(
                422,
                f"Player {item.player_id} does not have an approved "
                "registration for this club and season.",
            )

    lineup = (
        db.query(models.ClubLineup)
        .filter_by(club_id=club_id, season=data.season)
        .first()
    )

    old_values = None

    if lineup:
        old_assignments = (
            db.query(models.ClubLineupPlayer)
            .filter_by(lineup_id=lineup.id)
            .order_by(models.ClubLineupPlayer.sort_order)
            .all()
        )

        old_values = {
            "season": lineup.season,
            "formation": lineup.formation,
            "players": [
                {
                    "player_id": item.player_id,
                    "slot": item.slot,
                    "position_label": item.position_label,
                }
                for item in old_assignments
            ],
        }

        lineup.formation = data.formation
        lineup.updated_by = admin.id

        db.query(models.ClubLineupPlayer).filter_by(
            lineup_id=lineup.id
        ).delete(synchronize_session=False)
    else:
        lineup = models.ClubLineup(
            club_id=club_id,
            season=data.season,
            formation=data.formation,
            updated_by=admin.id,
        )
        db.add(lineup)

    db.flush()

    new_assignments = []

    for index, item in enumerate(data.players):
        position_label = expected_slots[item.slot]

        db.add(models.ClubLineupPlayer(
            lineup_id=lineup.id,
            player_id=item.player_id,
            slot=item.slot,
            position_label=position_label,
            sort_order=index,
        ))

        new_assignments.append({
            "player_id": item.player_id,
            "slot": item.slot,
            "position_label": position_label,
        })

    write_audit_log(
        db,
        admin,
        "ClubLineup",
        lineup.id,
        "Updated preferred starting line-up",
        old_values=old_values,
        new_values={
            "club_id": club_id,
            "season": data.season,
            "formation": data.formation,
            "players": new_assignments,
        },
    )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "The line-up could not be saved because of a data conflict.",
        )

    db.refresh(lineup)
    return _serialize_club_lineup(db, lineup)


@app.get("/api/clubs/{club_id}/profile")
def club_profile(club_id: int, db: Session = Depends(get_db)):
    club = db.get(models.Club, club_id)

    if not club:
        raise HTTPException(404, "Club not found")

    preferred_lineup = _get_public_club_lineup(db, club_id)

    # Approved registrations are the authoritative source for the squad.
    registrations = (
        db.query(models.PlayerRegistration)
        .filter_by(club_id=club_id, status="Approved")
        .order_by(
            models.PlayerRegistration.season.desc(),
            models.PlayerRegistration.shirt_number,
        )
        .all()
    )

    squad = []
    for registration in registrations:
        player = db.get(models.Player, registration.player_id)
        if not player:
            continue

        squad.append({
            "player_id": player.id,
            "full_name": player.full_name,
            "shirt_number": registration.shirt_number,
            "position": player.position,
            "photo_url": player.photo_url,
            "season": registration.season,
            "registration_id": registration.id,
            "registration_status": registration.status,
        })

    # Competition entries and positions, calculated within the correct group.
    competition_entries = (
        db.query(models.CompetitionEntry)
        .filter_by(club_id=club_id)
        .all()
    )

    competitions = []

    for entry in competition_entries:
        competition = db.get(models.Competition, entry.competition_id)
        if not competition:
            continue

        group = (
            db.get(models.CompetitionGroup, entry.group_id)
            if entry.group_id is not None else None
        )

        competition_has_groups = (
            db.query(models.CompetitionGroup)
            .filter_by(competition_id=competition.id)
            .first()
            is not None
        )

        # Never rank an unassigned club against every group.
        if competition_has_groups and entry.group_id is None:
            standings = []
        else:
            standings = calculate_club_profile_standings(
                competition.id,
                db,
                entry.group_id if competition_has_groups else None,
            )

        position_row = next(
            (row for row in standings if row["club_id"] == club_id),
            None,
        )

        competitions.append({
            "competition_id": competition.id,
            "name": competition.name,
            "category": competition.category,
            "level": competition.level,
            "zone": competition.zone,
            "season": competition.season,
            "status": competition.status,
            "group_id": group.id if group else None,
            "group_name": group.name if group else None,
            "position": position_row["position"] if position_row else None,
            "standings": position_row,
            "registered_clubs": len(standings),
        })

    # All fixtures and results involving this club.
    match_rows = (
        db.query(models.Match)
        .filter(
            (models.Match.home_club_id == club_id)
            | (models.Match.away_club_id == club_id)
        )
        .order_by(models.Match.kickoff.desc())
        .all()
    )

    fixtures = []

    for match in match_rows:
        competition = db.get(models.Competition, match.competition_id)
        home = db.get(models.Club, match.home_club_id)
        away = db.get(models.Club, match.away_club_id)

        fixtures.append({
            "match_id": match.id,
            "competition_id": match.competition_id,
            "competition": competition.name if competition else None,
            "season": competition.season if competition else None,
            "kickoff": match.kickoff,
            "venue": match.venue,
            "round_name": match.round_name,
            "status": match.status,
            "home_club_id": match.home_club_id,
            "home_club": home.name if home else None,
            "away_club_id": match.away_club_id,
            "away_club": away.name if away else None,
            "home_score": match.home_score,
            "away_score": match.away_score,
            "is_home": match.home_club_id == club_id,
        })

    # Historical match performances use MatchEvent.club_id, not Player.club_id.
    events = (
        db.query(models.MatchEvent)
        .join(
            models.Match,
            models.MatchEvent.match_id == models.Match.id,
        )
        .filter(
            models.MatchEvent.club_id == club_id,
            models.Match.status == "Played",
        )
        .all()
    )

    performer_totals = {}

    def add_performance(player_id, metric):
        if player_id is None:
            return

        player = db.get(models.Player, player_id)
        if not player:
            return

        key = player_id
        item = performer_totals.setdefault(key, {
            "player_id": player.id,
            "player": player.full_name,
            "position": player.position,
            "goals": 0,
            "assists": 0,
            "yellow_cards": 0,
            "red_cards": 0,
        })
        item[metric] += 1

    for event in events:
        match = db.get(models.Match, event.match_id)
        competition = (
            db.get(models.Competition, match.competition_id)
            if match else None
        )

        if not match or not competition:
            continue

        if event.event_type in ("Goal", "Yellow card", "Red card"):
            registered_at_match = player_was_registered_for_match(
                event.player_id,
                club_id,
                competition.season,
                match.kickoff,
                db,
            )

            if registered_at_match:
                if event.event_type == "Goal":
                    add_performance(event.player_id, "goals")
                elif event.event_type == "Yellow card":
                    add_performance(event.player_id, "yellow_cards")
                elif event.event_type == "Red card":
                    add_performance(event.player_id, "red_cards")

        # An assist is only counted when the assisting player was
        # approved for this same club and competition season.
        if event.event_type == "Goal" and event.related_player_id is not None:
            assist_registered_at_match = player_was_registered_for_match(
                event.related_player_id,
                club_id,
                competition.season,
                match.kickoff,
                db,
            )

            if assist_registered_at_match:
                add_performance(event.related_player_id, "assists")

    top_performers = sorted(
        performer_totals.values(),
        key=lambda row: (
            -row["goals"],
            -row["assists"],
            -row["yellow_cards"],
            row["player"].lower(),
        ),
    )[:10]

    # Disciplinary decisions are separate from match-event card statistics.
    disciplinary_rows = (
        db.query(models.DisciplinaryRecord)
        .filter_by(club_id=club_id)
        .order_by(models.DisciplinaryRecord.issued_at.desc())
        .all()
    )

    discipline = []
    for record in disciplinary_rows:
        player = (
            db.get(models.Player, record.player_id)
            if record.player_id is not None else None
        )
        discipline.append({
            "id": record.id,
            "player_id": record.player_id,
            "player": player.full_name if player else None,
            "match_id": record.match_id,
            "offence": record.offence,
            "sanction": record.sanction,
            "suspension_matches": record.suspension_matches,
            "served_matches": record.served_matches,
            "status": record.status,
            "decision_notes": record.decision_notes,
            "issued_at": record.issued_at,
        })

    return {
        "club": {
            "id": club.id,
            "name": club.name,
            "nickname": club.nickname,
            "home_ground": club.home_ground,
            "sub_county": club.sub_county,
            "badge_url": club.badge_url,
            "description": club.description,
            "verified": club.verified,
            "status": club.status,
        },
        "squad": squad,
        "lineup": preferred_lineup,
        "competitions": competitions,
        "fixtures": fixtures,
        "top_performers": top_performers,
        "disciplinary_records": discipline,
    }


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







# Opt-in API-Football extension; uses existing SQLAlchemy DB, admin auth and websocket.
from . import football_live
football_live.install(app, current_admin, live.broadcast)
