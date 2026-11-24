from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Optional

class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)
class CompetitionIn(BaseModel):
    name: str = Field(min_length=2, max_length=140); category: str = "Men"; level: str = "Regional"; zone: str = "Branch-wide"; season: str = "2026/27"; status: str = "Setup"; description: str = ""
class CompetitionOut(CompetitionIn, ORM): id: int


class CompetitionGroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    sort_order: int = Field(default=0, ge=0)


class CompetitionGroupOut(ORM):
    id: int
    competition_id: int
    name: str
    sort_order: int


class CompetitionGroupAssignmentIn(BaseModel):
    group_id: int | None = None
class ClubIn(BaseModel):
    name: str = Field(min_length=2, max_length=140); nickname: str = ""; home_ground: str = "To be confirmed"; sub_county: str = "Nairobi East"; badge_url: str = ""; description: str = ""; verified: bool = False; status: str = Field(default="Active", pattern="^(Active|Inactive|Suspended)$")
class ClubOut(ClubIn, ORM): id: int

class CompetitionClubOut(ClubOut):
    group_id: int | None = None
    group_name: str | None = None
class MatchIn(BaseModel):
    competition_id: int; home_club_id: int; away_club_id: int; kickoff: datetime; venue: str = "Venue to be confirmed"; status: str = "Scheduled"; home_score: Optional[int] = None; away_score: Optional[int] = None; round_name: str = "Matchday"; notes: str = ""
class MatchOut(MatchIn, ORM): id: int
class NewsIn(BaseModel): title: str; category: str = "Announcement"; body: str; published: bool = False
class NewsOut(NewsIn, ORM): id: int; created_at: datetime
class PlayerIn(BaseModel):
    club_id: int
    full_name: str = Field(min_length=2, max_length=160)
    shirt_number: int | None = Field(default=None, ge=1, le=99)
    position: str = "Unspecified"
    photo_url: str = ""
    season: str = "2026/27"

class PlayerOut(ORM):
    id: int
    club_id: int
    full_name: str
    shirt_number: int | None = None
    position: str
    photo_url: str
    registration_status: str
    season: str
class MatchEventIn(BaseModel): minute: int = Field(ge=0, le=150); event_type: str; club_id: int | None = None; player_id: int | None = None; related_player_id: int | None = None; notes: str = ""
class MatchEventOut(MatchEventIn, ORM): id: int; match_id: int; created_at: datetime
class LoginIn(BaseModel): email: str; password: str
class TokenOut(BaseModel): access_token: str; token_type: str = "bearer"

class PlayerRegistrationOut(ORM):
    id: int
    player_id: int
    club_id: int
    season: str
    shirt_number: int | None = None
    status: str
    registration_date: datetime | None = None
    approval_date: datetime | None = None
    release_date: datetime | None = None
    transfer_from_club_id: int | None = None
    notes: str = ""

class PlayerRegistrationDecisionIn(BaseModel):
    notes: str = Field(default="", max_length=1000)

class PlayerTransferIn(BaseModel):
    new_club_id: int
    season: str = Field(min_length=4, max_length=20)
    shirt_number: int | None = Field(default=None, ge=1, le=99)
    notes: str = Field(default="", max_length=1000)






# ============================================================
# CLUB LINEUP REQUEST SCHEMAS
# ============================================================

class ClubLineupPlayerIn(BaseModel):
    player_id: int = Field(ge=1)
    slot: str = Field(min_length=1, max_length=30)
    position_label: str = Field(min_length=1, max_length=40)


class ClubLineupIn(BaseModel):
    season: str = Field(min_length=4, max_length=20)
    formation: str = Field(
        default="4-3-3",
        pattern="^(4-3-3|4-4-2|4-2-3-1|3-5-2)$",
    )
    players: list[ClubLineupPlayerIn] = Field(
        min_length=11,
        max_length=11,
    )
