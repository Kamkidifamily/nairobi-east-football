
from datetime import datetime

from sqlalchemy import (
    String,
    Integer,
    Boolean,
    DateTime,
    ForeignKey,
    Text,
    UniqueConstraint,
    Index,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


# ============================================================
# COMPETITIONS
# Each competition record represents a specific competition
# group, division or zone for a particular season.
# ============================================================

class Competition(Base):
    __tablename__ = "competitions"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(140), index=True)
    category: Mapped[str] = mapped_column(String(40), default="Men")
    level: Mapped[str] = mapped_column(String(40), default="Regional")
    zone: Mapped[str] = mapped_column(String(60), default="Branch-wide")
    season: Mapped[str] = mapped_column(String(20), default="2026/27")
    status: Mapped[str] = mapped_column(String(30), default="Setup")
    description: Mapped[str] = mapped_column(Text, default="")

    matches = relationship("Match", back_populates="competition")
    entries = relationship(
        "CompetitionEntry",
        back_populates="competition",
        cascade="all, delete-orphan",
    )
    groups = relationship(
        "CompetitionGroup",
        back_populates="competition",
        cascade="all, delete-orphan",
    )


# ============================================================
# CLUBS
# ============================================================

class Club(Base):
    __tablename__ = "clubs"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(140), unique=True, index=True)
    nickname: Mapped[str] = mapped_column(String(100), default="")
    home_ground: Mapped[str] = mapped_column(String(140), default="To be confirmed")
    sub_county: Mapped[str] = mapped_column(String(100), default="Nairobi East")
    badge_url: Mapped[str] = mapped_column(String(500), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="Active", nullable=False)

    entries = relationship(
        "CompetitionEntry",
        back_populates="club",
        cascade="all, delete-orphan",
    )
    players = relationship(
        "Player",
        back_populates="club",
        cascade="all, delete-orphan",
    )
    player_registrations = relationship(
        "PlayerRegistration",
        back_populates="club",
        foreign_keys="PlayerRegistration.club_id",
    )


# ============================================================
# CLUB COMPETITION ENTRIES
# Existing table retained. Formal approval workflow will be
# added through a controlled migration in a later step.
# ============================================================

class CompetitionEntry(Base):
    __tablename__ = "competition_entries"

    __table_args__ = (
        UniqueConstraint(
            "competition_id",
            "club_id",
            name="uq_competition_club",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    competition_id: Mapped[int] = mapped_column(
        ForeignKey("competitions.id", ondelete="CASCADE")
    )
    club_id: Mapped[int] = mapped_column(
        ForeignKey("clubs.id", ondelete="CASCADE")
    )
    group_id: Mapped[int | None] = mapped_column(
        ForeignKey("competition_groups.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    competition = relationship("Competition", back_populates="entries")
    club = relationship("Club", back_populates="entries")
    group = relationship("CompetitionGroup", back_populates="entries")


class CompetitionGroup(Base):
    __tablename__ = "competition_groups"

    __table_args__ = (
        UniqueConstraint(
            "competition_id",
            "name",
            name="uq_competition_group_name",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    competition_id: Mapped[int] = mapped_column(
        ForeignKey("competitions.id", ondelete="CASCADE"),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(80))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    competition = relationship("Competition", back_populates="groups")
    entries = relationship("CompetitionEntry", back_populates="group")


# ============================================================
# PLAYERS
# ============================================================

class Player(Base):
    __tablename__ = "players"

    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(
        ForeignKey("clubs.id", ondelete="CASCADE"),
        index=True,
    )
    full_name: Mapped[str] = mapped_column(String(160), index=True)
    shirt_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    position: Mapped[str] = mapped_column(String(40), default="Unspecified")
    photo_url: Mapped[str] = mapped_column(String(500), default="")
    registration_status: Mapped[str] = mapped_column(String(30), default="Active")
    season: Mapped[str] = mapped_column(String(20), default="2026/27")

    club = relationship("Club", back_populates="players")
    registrations = relationship(
        "PlayerRegistration",
        back_populates="player",
        cascade="all, delete-orphan",
    )


# ============================================================
# PLAYER REGISTRATION HISTORY
# Records registrations and transfers without overwriting
# the player's historical registration records.
# ============================================================

class PlayerRegistration(Base):
    __tablename__ = "player_registrations"

    __table_args__ = (
        Index(
            "uq_player_registration_approved_player_season",
            "player_id",
            "season",
            unique=True,
            sqlite_where=text("status = 'Approved'"),
            postgresql_where=text("status = 'Approved'"),
        ),
        Index("ix_player_registration_season", "season"),
        Index("ix_player_registration_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    player_id: Mapped[int] = mapped_column(
        ForeignKey("players.id", ondelete="CASCADE"),
        index=True,
    )
    club_id: Mapped[int] = mapped_column(
        ForeignKey("clubs.id", ondelete="RESTRICT"),
        index=True,
    )
    season: Mapped[str] = mapped_column(String(20))
    shirt_number: Mapped[int | None] = mapped_column(Integer, nullable=True)

    status: Mapped[str] = mapped_column(String(30), default="Pending")
    registration_date: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )
    approval_date: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )
    release_date: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    transfer_from_club_id: Mapped[int | None] = mapped_column(
        ForeignKey("clubs.id", ondelete="SET NULL"),
        nullable=True,
    )

    notes: Mapped[str] = mapped_column(Text, default="")

    player = relationship("Player", back_populates="registrations")
    club = relationship(
        "Club",
        back_populates="player_registrations",
        foreign_keys=[club_id],
    )
    transfer_from_club = relationship(
        "Club",
        foreign_keys=[transfer_from_club_id],
    )


# ============================================================
# MATCHES
# ============================================================

class Match(Base):
    __tablename__ = "matches"

    id: Mapped[int] = mapped_column(primary_key=True)

    competition_id: Mapped[int] = mapped_column(
        ForeignKey("competitions.id"),
        index=True,
    )
    home_club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"))
    away_club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"))

    kickoff: Mapped[datetime] = mapped_column(DateTime, index=True)
    venue: Mapped[str] = mapped_column(String(160), default="Venue to be confirmed")
    status: Mapped[str] = mapped_column(String(30), default="Scheduled")

    home_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_score: Mapped[int | None] = mapped_column(Integer, nullable=True)

    round_name: Mapped[str] = mapped_column(String(80), default="Matchday")
    notes: Mapped[str] = mapped_column(Text, default="")

    competition = relationship("Competition", back_populates="matches")
    home_club = relationship("Club", foreign_keys=[home_club_id])
    away_club = relationship("Club", foreign_keys=[away_club_id])

    events = relationship(
        "MatchEvent",
        back_populates="match",
        cascade="all, delete-orphan",
    )
    official_assignments = relationship(
        "MatchOfficialAssignment",
        back_populates="match",
        cascade="all, delete-orphan",
    )
    disciplinary_records = relationship(
        "DisciplinaryRecord",
        back_populates="match",
    )


# ============================================================
# MATCH EVENTS
# ============================================================

class MatchEvent(Base):
    __tablename__ = "match_events"

    id: Mapped[int] = mapped_column(primary_key=True)

    match_id: Mapped[int] = mapped_column(
        ForeignKey("matches.id", ondelete="CASCADE"),
        index=True,
    )

    minute: Mapped[int] = mapped_column(Integer, default=0)
    event_type: Mapped[str] = mapped_column(String(40))

    club_id: Mapped[int | None] = mapped_column(
        ForeignKey("clubs.id"),
        nullable=True,
    )
    player_id: Mapped[int | None] = mapped_column(
        ForeignKey("players.id"),
        nullable=True,
    )
    related_player_id: Mapped[int | None] = mapped_column(
        ForeignKey("players.id"),
        nullable=True,
    )

    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    match = relationship("Match", back_populates="events")
    club = relationship("Club")
    player = relationship("Player", foreign_keys=[player_id])
    related_player = relationship("Player", foreign_keys=[related_player_id])


# ============================================================
# MATCH OFFICIALS
# ============================================================

class MatchOfficial(Base):
    __tablename__ = "match_officials"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(160), index=True)

    registration_number: Mapped[str | None] = mapped_column(
        String(80),
        unique=True,
        nullable=True,
    )

    association: Mapped[str] = mapped_column(String(140), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    assignments = relationship(
        "MatchOfficialAssignment",
        back_populates="official",
    )


# ============================================================
# MATCH OFFICIAL ASSIGNMENTS
# A match can have a referee, assistant referees and other
# officials. One official is assigned to one role per match.
# ============================================================

class MatchOfficialAssignment(Base):
    __tablename__ = "match_official_assignments"

    __table_args__ = (
        UniqueConstraint(
            "match_id",
            "role",
            name="uq_match_official_role",
        ),
        Index("ix_official_assignment_match", "match_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    match_id: Mapped[int] = mapped_column(
        ForeignKey("matches.id", ondelete="CASCADE"),
    )
    official_id: Mapped[int] = mapped_column(
        ForeignKey("match_officials.id", ondelete="RESTRICT"),
    )

    role: Mapped[str] = mapped_column(String(40))
    appointment_status: Mapped[str] = mapped_column(
        String(30),
        default="Appointed",
    )
    notes: Mapped[str] = mapped_column(Text, default="")

    match = relationship("Match", back_populates="official_assignments")
    official = relationship("MatchOfficial", back_populates="assignments")


# ============================================================
# DISCIPLINARY RECORDS
# ============================================================

class DisciplinaryRecord(Base):
    __tablename__ = "disciplinary_records"

    id: Mapped[int] = mapped_column(primary_key=True)

    player_id: Mapped[int | None] = mapped_column(
        ForeignKey("players.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    club_id: Mapped[int | None] = mapped_column(
        ForeignKey("clubs.id", ondelete="SET NULL"),
        nullable=True,
    )
    match_id: Mapped[int | None] = mapped_column(
        ForeignKey("matches.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    offence: Mapped[str] = mapped_column(String(180))
    sanction: Mapped[str] = mapped_column(String(180), default="")
    suspension_matches: Mapped[int] = mapped_column(Integer, default=0)
    served_matches: Mapped[int] = mapped_column(Integer, default=0)

    status: Mapped[str] = mapped_column(String(30), default="Pending")
    decision_notes: Mapped[str] = mapped_column(Text, default="")

    issued_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.utcnow,
    )

    player = relationship("Player")
    club = relationship("Club")
    match = relationship("Match", back_populates="disciplinary_records")


# ============================================================
# NEWS
# ============================================================

class NewsArticle(Base):
    __tablename__ = "news"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(180))
    category: Mapped[str] = mapped_column(String(60), default="Announcement")
    body: Mapped[str] = mapped_column(Text)
    published: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.utcnow,
    )


# ============================================================
# ADMINISTRATORS
# ============================================================

class AdminUser(Base):
    __tablename__ = "admins"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(180), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    audit_logs = relationship("AuditLog", back_populates="admin")


# ============================================================
# AUDIT LOG
# Records important administrative changes.
# Entity IDs are stored without polymorphic foreign keys so
# historical audit records survive deletion of other records.
# ============================================================

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)

    admin_id: Mapped[int | None] = mapped_column(
        ForeignKey("admins.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    entity_type: Mapped[str] = mapped_column(String(80), index=True)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    action: Mapped[str] = mapped_column(String(80))
    old_values: Mapped[str] = mapped_column(Text, default="")
    new_values: Mapped[str] = mapped_column(Text, default="")

    ip_address: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.utcnow,
        index=True,
    )

    admin = relationship("AdminUser", back_populates="audit_logs")


# ============================================================
# CLUB LINEUPS
# A club's explicitly selected preferred starting XI per season.
# ============================================================

class ClubLineup(Base):
    __tablename__ = "club_lineups"

    __table_args__ = (
        UniqueConstraint(
            "club_id",
            "season",
            name="uq_club_lineup_season",
        ),
        Index("ix_club_lineup_club", "club_id"),
        Index("ix_club_lineup_season", "season"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    club_id: Mapped[int] = mapped_column(
        ForeignKey("clubs.id", ondelete="CASCADE"),
        nullable=False,
    )

    season: Mapped[str] = mapped_column(String(20), nullable=False)
    formation: Mapped[str] = mapped_column(
        String(20),
        default="4-3-3",
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    updated_by: Mapped[int | None] = mapped_column(
        ForeignKey("admins.id", ondelete="SET NULL"),
        nullable=True,
    )


# ============================================================
# CLUB LINEUP PLAYERS
# Each record assigns one registered player to one pitch slot.
# ============================================================

class ClubLineupPlayer(Base):
    __tablename__ = "club_lineup_players"

    __table_args__ = (
        UniqueConstraint(
            "lineup_id",
            "slot",
            name="uq_lineup_player_slot",
        ),
        UniqueConstraint(
            "lineup_id",
            "player_id",
            name="uq_lineup_player_identity",
        ),
        Index("ix_lineup_player_lineup", "lineup_id"),
        Index("ix_lineup_player_player", "player_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    lineup_id: Mapped[int] = mapped_column(
        ForeignKey("club_lineups.id", ondelete="CASCADE"),
        nullable=False,
    )

    player_id: Mapped[int] = mapped_column(
        ForeignKey("players.id", ondelete="RESTRICT"),
        nullable=False,
    )

    slot: Mapped[str] = mapped_column(String(30), nullable=False)
    position_label: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
