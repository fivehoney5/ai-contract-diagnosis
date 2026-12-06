from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AwareDatetime, BaseModel

from app.api.deps import get_analysis_store, get_current_user, get_reminder_store
from app.core.config import Settings, get_settings
from app.services.analysis_store import AnalysisStore
from app.services.auth_store import User
from app.services.reminders import ReminderStore, reminder_times

router = APIRouter(prefix="/analyses", tags=["reminders"])
SettingsDep = Annotated[Settings, Depends(get_settings)]
ReminderStoreDep = Annotated[ReminderStore, Depends(get_reminder_store)]


class ReminderRequest(BaseModel):
    payment_at: AwareDatetime
    monitor_until: AwareDatetime | None = None


def require_owned_analysis(
    analysis_id: str,
    user: Annotated[User, Depends(get_current_user)],
    analyses: Annotated[AnalysisStore, Depends(get_analysis_store)],
) -> None:
    if analyses.get(analysis_id, user_id=user.user_id) is None:
        raise HTTPException(404, "분석 결과가 없어요.")


def pending_items(store: ReminderStore, analysis_id: str, now: datetime):
    return [
        {"due_at": datetime.fromtimestamp(due, timezone.utc).isoformat(), "kind": kind}
        for due, kind in store.pending(analysis_id, int(now.timestamp()))
    ]


@router.get("/{analysis_id}/reminders", dependencies=[Depends(require_owned_analysis)])
def get_reminders(analysis_id: str, settings: SettingsDep, store: ReminderStoreDep):
    if not settings.reminders_enabled:
        return {"enabled": False, "pending": []}
    return {
        "enabled": True,
        "pending": pending_items(store, analysis_id, datetime.now(timezone.utc)),
    }


@router.put("/{analysis_id}/reminders", dependencies=[Depends(require_owned_analysis)])
def set_reminders(
    analysis_id: str, request: ReminderRequest, settings: SettingsDep, store: ReminderStoreDep,
):
    if not settings.reminders_enabled:
        raise HTTPException(503, "서버 이메일 알림을 사용할 수 없어요. 캘린더 파일을 이용해 주세요.")
    now = datetime.now(timezone.utc)
    try:
        times = reminder_times(request.payment_at, request.monitor_until, now)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    store.schedule(analysis_id, times, int(now.timestamp()))
    return {"enabled": True, "pending": pending_items(store, analysis_id, now)}


@router.delete("/{analysis_id}/reminders", dependencies=[Depends(require_owned_analysis)])
def cancel_reminders(analysis_id: str, settings: SettingsDep, store: ReminderStoreDep):
    if not settings.reminders_enabled:
        return {"enabled": False, "pending": []}
    now = datetime.now(timezone.utc)
    store.schedule(analysis_id, [], int(now.timestamp()))
    return {"enabled": True, "pending": pending_items(store, analysis_id, now)}
