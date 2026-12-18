from enum import StrEnum, auto


class NewsTopic(StrEnum):
    """Темы новостей и интересов пользователя."""

    SPACE_AND_ASTRONOMY = auto()
    ENGINEERING_AND_TECHNOLOGY = auto()
    EARTH_AND_ENVIRONMENT = auto()
    PHYSICS_AND_CHEMISTRY = auto()
    BIOLOGY_AND_EVOLUTION = auto()
    ENERGY = auto()
    HEALTH_MEDICINE_AND_NUTRITION = auto()
    PSYCHOLOGY_AND_BEHAVIOR = auto()
    HISTORY_AND_ARCHAEOLOGY = auto()
    EDUCATION = auto()
    BUSINESS_AND_INDUSTRY = auto()
    AI_AND_COMPUTING = auto()
