"""Resolve the patient's selected card on the server, before and after a model turn."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
import hashlib
import json
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.models.db_models import EHRProfile, get_utc_now
from src.simple_agent.profile_context import ProfileContext, clinical_labels
from src.simple_agent.session import Session


class ProfileChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    action: Literal["CONFIRM", "SKIP"]


def _age(profile: EHRProfile) -> int | None:
    if profile.age is not None:
        return profile.age if 0 <= profile.age <= 125 else None
    if profile.dob is None:
        return None
    born = profile.dob.date()
    today: date = get_utc_now().date()
    years = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    return years if 0 <= years <= 125 else None


@dataclass(frozen=True)
class Card:
    owner: str
    profile_id: str
    revision: str
    name: str
    relationship: str
    context: ProfileContext

    def request_review(self, *, changed: bool) -> HTTPException:
        return HTTPException(
            status_code=409,
            detail={
                "code": "PROFILE_REVIEW_REQUIRED",
                "changed": changed,
                "revision": self.revision,
                "name": self.name,
                "relationship": self.relationship,
                "context": {**asdict(self.context), "bmi": self.context.bmi},
            },
            headers={"Cache-Control": "no-store"},
        )

    def apply(
        self, engine: Session, previous: dict[str, str] | None, choice: ProfileChoice | None,
    ) -> dict[str, str] | None:
        # A cleared card also invalidates the previous gender and pending sign-off.
        engine.card_gender = None
        engine.card_relationship = None
        engine.reviewed_profile = None
        review = choice.model_dump() if choice else previous
        if review != previous or (previous and previous.get("revision") != self.revision):
            engine.confirmation_offered = False
            if "SELF" in engine.parked_subjects:
                engine.parked_subjects["SELF"]["confirmation_offered"] = False
        if not self.context.question_hints():
            return None
        if not review or review.get("revision") != self.revision or review.get("action") not in ("CONFIRM", "SKIP"):
            raise self.request_review(changed=bool(previous or choice))
        if review["action"] == "CONFIRM":
            engine.card_gender = self.context.gender
            engine.card_relationship = self.relationship
            engine.reviewed_profile = self.context
        return review


async def read_card(db: AsyncSession, owner: str, profile_id: str, *, lock: bool = False) -> Card:
    query = select(EHRProfile).where(EHRProfile.id == profile_id, EHRProfile.user_id == owner)
    if lock:
        # Don't hold a lock during model I/O. Bypass the ORM identity map at
        # commit time so edits from another tab cannot race a clinical answer.
        query = query.with_for_update(read=True).execution_options(populate_existing=True)
    profile = (await db.execute(query)).scalars().first()
    if profile is None:
        raise HTTPException(404, "Không tìm thấy hồ sơ y tế tương thích.")
    gender = (profile.gender or "").strip().upper()
    blood = (profile.blood_type or "").strip().upper()
    context = ProfileContext(
        age=_age(profile),
        gender=gender if gender in {"MALE", "FEMALE", "OTHER"} else None,
        blood_type=blood if blood in {"A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"} else None,
        height_cm=profile.height_cm if 1 <= (profile.height_cm or 0) < 300 else None,
        weight_kg=profile.weight_kg if 0 < (profile.weight_kg or 0) < 500 else None,
        chronic_conditions=tuple(clinical_labels(profile.chronic_conditions)),
        allergies=tuple(clinical_labels(profile.allergies, details=("severity",))),
        daily_medications=tuple(clinical_labels(profile.daily_medications, details=("dosage", "frequency"))),
    )
    # A change in dose or severity matters even when the display name did
    # not change. The token is a revision, never an authorization credential.
    identity = [owner, profile.id, profile.full_name, profile.relationship_type, profile.dob,
                profile.updated_at, asdict(context), profile.allergies, profile.daily_medications]
    revision = hashlib.sha256(json.dumps(identity, sort_keys=True, default=str).encode()).hexdigest()
    return Card(owner, profile_id, revision, profile.full_name, profile.relationship_type, context)
