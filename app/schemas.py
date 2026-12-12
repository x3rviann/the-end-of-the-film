from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

USERNAME_RE = r"^[\w.\-]{3,20}$"


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=20, pattern=USERNAME_RE)
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=128)


class _Stripped(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class EndingIn(_Stripped):
    title_id: int
    season: int = Field(default=0, ge=0, le=100)
    text: str = Field(min_length=10, max_length=4000)


class VoteIn(BaseModel):
    value: int = Field(ge=-1, le=1)


class CommentIn(_Stripped):
    text: str = Field(min_length=1, max_length=300)


class ReportIn(_Stripped):
    ending_id: Optional[int] = None
    comment_id: Optional[int] = None
    reason: str = Field(min_length=3, max_length=300)


class StatusIn(BaseModel):
    status: Literal["approved", "rejected"]


class BanIn(BaseModel):
    banned: bool
