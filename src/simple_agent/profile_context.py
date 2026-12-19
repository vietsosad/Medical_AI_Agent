"""Read-only background for asking questions. Never part of decision_facts."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from .corpus import fold

# Fixed options in ChronicConditionsSelector, plus common exact spellings
# on legacy cards. Never send custom free text to the question writer.
_HISTORY_TOPICS = {
    "coronary_stent": ("Coronary Stented (Stent mạch vành LAD)", "Stent mạch vành"),
    "hypertension": ("Hypertension Stage 2 (Tăng huyết áp)", "Tăng huyết áp", "Huyết áp cao", "Hypertension"),
    "diabetes": ("Diabetes Type 2 (Đái tháo đường Tuýp 2)", "Đái tháo đường", "Tiểu đường", "Diabetes"),
    "asthma_or_copd": ("Chronic Asthma / COPD (Hen suyễn phế quản)", "Hen suyễn", "Hen phế quản", "COPD"),
    "kidney_disease": ("Chronic Kidney Disease (Bệnh Thận Mạn)", "Bệnh thận mạn"),
    "cardiovascular": ("Cardiovascular Disease (Bệnh Lý Tim Mạch)", "Bệnh tim mạch"),
    "dyslipidemia": ("Dyslipidemia (Rối loạn Lipid máu)", "Rối loạn lipid máu"),
    "gastric_ulcer": ("Gastric Ulcer (Viêm loét dạ dày)", "Viêm loét dạ dày"),
}
_TOPIC_BY_LABEL = {fold(label): topic for topic, labels in _HISTORY_TOPICS.items() for label in labels}


def clinical_labels(values: list[Any] | None, *, details: tuple[str, ...] = ()) -> list[str]:
    """Old cards store strings, EHR Lite stores objects. Never stringify a whole object."""
    labels = []
    for item in values or []:
        value = item.get("name") if isinstance(item, dict) else item
        if isinstance(value, str) and (name := " ".join(value.split())):
            extra = []
            if isinstance(item, dict):
                for field in details:
                    raw = item.get(field)
                    if isinstance(raw, str) and (detail := " ".join(raw.split())):
                        if field == "severity":
                            detail = {"HIGH": "mức cao", "MEDIUM": "mức vừa", "LOW": "mức thấp"}.get(detail, detail)
                        extra.append(detail)
            if extra:
                name += f" ({', '.join(extra)})"
            labels.append(name)
    return list(dict.fromkeys(labels))


@dataclass(frozen=True)
class ProfileContext:
    age: int | None
    gender: str | None
    height_cm: float | None
    weight_kg: float | None
    blood_type: str | None
    chronic_conditions: tuple[str, ...]
    allergies: tuple[str, ...]
    daily_medications: tuple[str, ...]

    @property
    def history_topics(self) -> list[str]:
        return sorted({topic for label in self.chronic_conditions if (topic := _TOPIC_BY_LABEL.get(fold(label)))})

    @property
    def bmi(self) -> float | None:
        if self.height_cm and self.weight_kg:
            return round(self.weight_kg / (self.height_cm / 100) ** 2, 1)
        return None

    def question_hints(self) -> dict[str, Any]:
        """Only for the non-tool-calling question writer, never the fact extractor.

        Keep free-text entries local. The writer gets typed values and category
        flags, with no names, identifiers, medication instructions or raw notes.
        An empty list is unknown, not a denial.
        """
        values = {
            "age_years": self.age, "gender": self.gender, "height_cm": self.height_cm,
            "weight_kg": self.weight_kg, "bmi": self.bmi, "blood_type": self.blood_type,
            "chronic_history_reported": True if self.chronic_conditions else None,
            "history_topics": self.history_topics or None,
            "medication_history_reported": True if self.daily_medications else None,
            "allergy_history_reported": True if self.allergies else None,
        }
        return {k: v for k, v in values.items() if v is not None}

    def related_to(self, target: dict[str, Any]) -> bool:
        """Break ties only among already eligible questions, without inventing targets."""
        wording = fold(f"{target.get('name', '')} {target.get('lay_terms', '')}")
        words = set(re.findall(r"\w+", wording))
        if self.allergies and "di ung" in wording:
            return True
        if "hypertension" in self.history_topics and "huyet ap" in wording:
            return True
        for label in (*self.chronic_conditions, *self.daily_medications, *self.allergies):
            terms = set(re.findall(r"\w+", fold(label.partition("(")[0])))
            if terms and terms <= words and (len(terms) > 1 or len(label) >= 4):
                return True
        return False

    def handoff(self) -> str:
        """Snapshot for the immutable handoff, separate from protocol evidence."""
        parts: list[str] = []
        if self.age is not None:
            parts.append(f"{self.age} tuổi")
        if self.gender:
            parts.append({"MALE": "nam", "FEMALE": "nữ", "OTHER": "giới tính khác"}[self.gender])
        if self.height_cm:
            parts.append(f"{self.height_cm:g} cm")
        if self.weight_kg:
            parts.append(f"{self.weight_kg:g} kg")
        if self.bmi is not None:
            parts.append(f"BMI {self.bmi:g}")
        if self.blood_type:
            parts.append(f"nhóm máu {self.blood_type}")
        for title, labels in (("bệnh nền", self.chronic_conditions), ("dị ứng", self.allergies),
                              ("thuốc đang dùng", self.daily_medications)):
            if labels:
                parts.append(f"{title} gồm {', '.join(labels)}")
        return "Người dùng đã xác nhận hồ sơ trong phiên. Cần đối chiếu lại " + ", ".join(parts) + "."
