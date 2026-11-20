from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Optional

class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)
class CompetitionIn(BaseModel):
    name: str = Field(min_length=2, max_length=140); category: str = "Men"; level: str = "Regional"; zone: str = "Branch-wide"; season: str = "2026/27"; status: str = "Setup"; description: str = ""
class CompetitionOut(CompetitionIn, ORM): id: int
class ClubIn(BaseModel):
    name: str = Field(min_length=2, max_length=140); nickname: str = ""; home_ground: str = "To be confirmed"; sub_county: str = "Nairobi East"; badge_url: str = ""; description: str = ""; verified: bool = False
class ClubOut(ClubIn, ORM): id: int
class MatchIn(BaseModel):
    competition_id: int; home_club_id: int; away_club_id: int; kickoff: datetime; venue: str = "Venue to be confirmed"; status: str = "Scheduled"; home_score: Optional[int] = None; away_score: Optional[int] = None; round_name: str = "Matchday"; notes: str = ""
class MatchOut(MatchIn, ORM): id: int
class NewsIn(BaseModel): title: str; category: str = "Announcement"; body: str; published: bool = False
class NewsOut(NewsIn, ORM): id: int; created_at: datetime
class PlayerIn(BaseModel): club_id: int; full_name: str = Field(min_length=2, max_length=160); shirt_number: int | None = None; position: str = "Unspecified"; photo_url: str = ""; registration_status: str = "Active"; season: str = "2026/27"
class PlayerOut(PlayerIn, ORM): id: int
class MatchEventIn(BaseModel): minute: int = Field(ge=0, le=150); event_type: str; club_id: int | None = None; player_id: int | None = None; related_player_id: int | None = None; notes: str = ""
class MatchEventOut(MatchEventIn, ORM): id: int; match_id: int; created_at: datetime
class LoginIn(BaseModel): email: str; password: str
class TokenOut(BaseModel): access_token: str; token_type: str = "bearer"
