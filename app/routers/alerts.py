import httpx
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AlertChannel, User
from app.schemas import AlertChannelCreate, AlertChannelOut
from app.security import get_current_user
from app.services import alerts
from app.services.incidents import AlertEvent
from app.timeutil import utcnow

router = APIRouter(prefix="/api/alert-channels", tags=["alerts"])


def _owned_channel(channel_id: int, user: User, db: Session) -> AlertChannel:
    channel = db.get(AlertChannel, channel_id)
    if channel is None or channel.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Alert channel not found")
    return channel


@router.get("", response_model=list[AlertChannelOut])
def list_channels(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(
        select(AlertChannel).where(AlertChannel.owner_id == user.id).order_by(AlertChannel.id)
    ).all()


@router.post("", response_model=AlertChannelOut, status_code=status.HTTP_201_CREATED)
def create_channel(
    body: AlertChannelCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    channel = AlertChannel(
        owner_id=user.id, name=body.name, kind=body.kind, target_url=str(body.target_url)
    )
    db.add(channel)
    db.commit()
    return channel


@router.delete("/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_channel(
    channel_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    db.delete(_owned_channel(channel_id, user, db))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{channel_id}/test")
async def test_channel(
    channel_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    channel = _owned_channel(channel_id, user, db)
    target = alerts.ChannelTarget(channel.id, channel.owner_id, channel.kind, channel.target_url)
    event = AlertEvent(
        kind="test",
        owner_id=user.id,
        monitor_id=None,
        monitor_name="Test alert",
        url="",
        at=utcnow(),
    )
    async with httpx.AsyncClient(timeout=10) as client:
        delivered = await alerts.send(client, target, event)
    if not delivered:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "The channel did not accept the test alert"
        )
    return {"delivered": True}
