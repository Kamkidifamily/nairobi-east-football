from datetime import datetime
from sqlalchemy import String, Integer, Boolean, DateTime, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base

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
    entries = relationship("CompetitionEntry", back_populates="competition", cascade="all, delete-orphan")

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
    entries = relationship("CompetitionEntry", back_populates="club", cascade="all, delete-orphan")
    players = relationship("Player", back_populates="club", cascade="all, delete-orphan")

class CompetitionEntry(Base):
    __tablename__ = "competition_entries"
    __table_args__ = (UniqueConstraint("competition_id", "club_id", name="uq_competition_club"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id", ondelete="CASCADE"))
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id", ondelete="CASCADE"))
    competition = relationship("Competition", back_populates="entries")
    club = relationship("Club", back_populates="entries")

class Player(Base):
    __tablename__ = "players"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id", ondelete="CASCADE"), index=True)
    full_name: Mapped[str] = mapped_column(String(160), index=True)
    shirt_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    position: Mapped[str] = mapped_column(String(40), default="Unspecified")
    photo_url: Mapped[str] = mapped_column(String(500), default="")
    registration_status: Mapped[str] = mapped_column(String(30), default="Active")
    season: Mapped[str] = mapped_column(String(20), default="2026/27")
    club = relationship("Club", back_populates="players")

class Match(Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id"), index=True)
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
    events = relationship("MatchEvent", back_populates="match", cascade="all, delete-orphan")

class MatchEvent(Base):
    __tablename__ = "match_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), index=True)
    minute: Mapped[int] = mapped_column(Integer, default=0)
    event_type: Mapped[str] = mapped_column(String(40))
    club_id: Mapped[int | None] = mapped_column(ForeignKey("clubs.id"), nullable=True)
    player_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"), nullable=True)
    related_player_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    match = relationship("Match", back_populates="events")
    club = relationship("Club")
    player = relationship("Player", foreign_keys=[player_id])
    related_player = relationship("Player", foreign_keys=[related_player_id])

class NewsArticle(Base):
    __tablename__ = "news"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(180))
    category: Mapped[str] = mapped_column(String(60), default="Announcement")
    body: Mapped[str] = mapped_column(Text)
    published: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class AdminUser(Base):
    __tablename__ = "admins"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(180), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
