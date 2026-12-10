from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.profile.service import InterestCode, ZodiacSign


class ProfileWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    birth_date: date
    interests: list[InterestCode] = Field(max_length=len(InterestCode))

    @field_validator("interests")
    @classmethod
    def reject_duplicate_interests(cls, interests: list[InterestCode]) -> list[InterestCode]:
        if len(set(interests)) != len(interests):
            raise ValueError("Коды интересов не должны повторяться")
        return interests


class ProfileRead(BaseModel):
    birth_date: date
    interests: list[str]
    age: int
    zodiac_sign: ZodiacSign
