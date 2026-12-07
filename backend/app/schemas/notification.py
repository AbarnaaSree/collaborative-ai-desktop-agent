from datetime import datetime

from pydantic import BaseModel, ConfigDict


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    agent_id: int | None
    event_type: str
    title: str
    message: str
    is_read: bool
    created_at: datetime
    read_at: datetime | None


class UnreadNotificationCountResponse(BaseModel):
    unread_count: int


class MarkAllNotificationsReadResponse(BaseModel):
    updated_count: int