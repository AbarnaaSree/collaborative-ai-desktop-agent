
from pydantic import BaseModel, Field


class AgentCapabilityReportItem(BaseModel):
    capability_key: str = Field(min_length=1, max_length=100)
    version: str | None = Field(default=None, max_length=50)


class AgentCapabilityReportRequest(BaseModel):
    capabilities: list[AgentCapabilityReportItem]
