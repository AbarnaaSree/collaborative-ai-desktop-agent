
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.capability import CapabilityResponse
from app.services.capability_registry import (
    get_capability,
    list_capabilities,
)
from app.services.capability_registry_service import (
    get_capability_by_key,
    list_active_capabilities,
)


router = APIRouter(
    prefix="/capabilities",
    tags=["Capabilities"],
)


@router.get(
    "",
    response_model=list[CapabilityResponse],
    status_code=status.HTTP_200_OK,
)
def get_capabilities():
    """List existing registered agent types."""

    return list_capabilities()


# Database-backed capability registry

@router.get(
    "/registry",
    status_code=status.HTTP_200_OK,
)
def get_capability_registry(db: Session = Depends(get_db)):
    """List all active capabilities from the database."""

    capabilities = list_active_capabilities(db)

    return [
        {
            "id": capability.id,
            "capability_key": capability.capability_key,
            "name": capability.name,
            "description": capability.description,
            "category": capability.category,
            "requires_desktop_agent": capability.requires_desktop_agent,
            "is_active": capability.is_active,
        }
        for capability in capabilities
    ]


@router.get(
    "/registry/{capability_key}",
    status_code=status.HTTP_200_OK,
)
def get_registry_capability(
    capability_key: str,
    db: Session = Depends(get_db),
):
    """Retrieve an active database capability by its key."""

    capability = get_capability_by_key(db, capability_key)

    if capability is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Capability not found",
        )

    return {
        "id": capability.id,
        "capability_key": capability.capability_key,
        "name": capability.name,
        "description": capability.description,
        "category": capability.category,
        "requires_desktop_agent": capability.requires_desktop_agent,
        "is_active": capability.is_active,
    }


@router.get(
    "/{agent_type}",
    response_model=CapabilityResponse,
    status_code=status.HTTP_200_OK,
)
def get_capability_details(agent_type: str):
    """Retrieve details for an existing registered agent type."""

    capability = get_capability(agent_type)

    if capability is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent capability not found",
        )

    return capability
