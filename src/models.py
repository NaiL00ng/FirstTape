from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Item:
    source: str
    title: str
    url: str
    published: datetime
    summary: str = ""
    priority: int = 0
    date_only: bool = False  # published is then midnight in the source’s own timezone
