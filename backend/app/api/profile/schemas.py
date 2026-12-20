from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.profile.service import ZodiacSign
from app.news_topics import NewsTopic


class ProfileWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    birth_date: date
    interests: list[NewsTopic] = Field(max_length=len(NewsTopic))

    @field_validator("interests")
    @classmethod
    def reject_duplicate_interests(cls, interests: list[NewsTopic]) -> list[NewsTopic]:
        if len(set(interests)) != len(interests):
            raise ValueError("Коды интересов не должны повторяться")
        return interests


class ProfileRead(BaseModel):
    birth_date: date
    interests: list[NewsTopic]
    age: int
    zodiac_sign: ZodiacSign
