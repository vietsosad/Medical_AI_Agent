"""Which complaint a criterion is written for, where its conditions do not say.

"Mild abdominal pain requiring only one ED resource" asks for a pain score of
at most 4 and one resource, and for nothing about the abdomen. A cut finger
proves it. The level is right (the general ESI 4 criterion gives the same one),
but the sentence a nurse then reads as the grounds is about another patient.

The corpus has no field for this, so the table below names the complaint of
every criterion that can be proven without it: by vital signs, a pain score, an
onset, a trend, a resource count or a general state such as a threatened
airway. Each was read from its own sentence by a developer; no clinician has
reviewed the reading.

It chooses what is cited, never what is decided. A danger sign counts whatever
the complaint, and a case left without a level would wait at the end of the
queue. When nothing else proves the level the criterion stays cited, and the
handoff says whom it was written for.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from .session import Session


@dataclass(frozen=True)
class _Complaint:
    #: As staff read it.
    label: str
    #: Words of a concept id, or of a fact answered YES, that mean the case has this complaint.
    words: str
    #: Criteria whose sentence is about it, without the ``atom:`` prefix.
    criteria: str


_COMPLAINTS = (
    _Complaint(
        "đau bụng, tiêu hóa",
        """abdominal epigastric peritoneal flank pelvic suprapubic renal_colic gastrointestinal nausea vomiting
        diarrhea stool constipation obstipation defecation evacuation tenesmus rectal melena hematemesis
        hematochezia heartburn indigestion acid_regurgitation bloating belching flatulence pass_gas jaundice""",
        """esi_2_danger_zone_tachycardia_v2 esi_2_extreme_fever esi_2_extreme_tachycardia_with_pain
        esi_2_hypotension_with_pain esi_2_hypothermia esi_2_hypoxemia_abdominal_pain esi_2_severe_abdominal_distress
        esi_2_severe_abdominal_pain esi_2_severe_abdominal_pain_high_fever esi_2_severe_abdominal_pain_hypotension
        esi_2_severe_abdominal_pain_tachycardia esi_2_sudden_severe_pain esi_2_tachycardia_hypotension_gi_symptoms
        esi_2_tachypnea_abdominal_pain esi_2_worsening_severe_pain esi_3_fever_with_moderate_pain
        esi_3_moderate_abdominal_pain_multi_resource esi_3_worsening_moderate_pain
        esi_2_vomiting_with_hemodynamic_concern esi_4_mild_abdominal_pain_single_resource""",
    ),
    _Complaint(
        "đau khớp",
        "joint arthralgia knee_pain hip_pain shoulder_pain ankle_pain elbow_pain wrist_pain",
        """esi_2_hypotension_multiple_systemic_symptoms esi_2_severe_pain_with_tachypnea esi_2_sudden_severe_joint_pain
        esi_2_tachycardia_with_chills esi_2_tachypnea_multiple_systemic_symptoms
        esi_5_gradual_stable_mild_joint_pain""",
    ),
    _Complaint("đau đầu", "headache", "esi_2_sudden_headache_facial_asymmetry esi_2_thunderclap_severe_headache"),
    _Complaint(
        "đau răng miệng, hàm mặt",
        """oral mouth tooth toothache dental gum tongue lip jaw facial trismus malocclusion chewing
        temporomandibular mucosal""",
        "esi_2_severe_worsening_oral_pain",
    ),
    _Complaint(
        "đau ngực, tim mạch, hô hấp",
        """chest cardiac cardiorespiratory heartbeat palpitation palpitations tachycardia hypotension shock
        circulatory hemodynamic perfusion cyanosis syncope presyncope dizziness lightheadedness collapse breath
        breathing dyspnea respiratory orthopnea tachypnea apnea wheezing stridor cough hemoptysis""",
        """esi_2_severe_bradycardia esi_2_severe_tachycardia esi_2_severe_tachypnea
        esi_2_sudden_chest_pattern_hypotension""",
    ),
    _Complaint(
        "chấn thương, vết thương",
        """injury trauma traumatic penetrating wound laceration abrasion bite sting snakebite burn fracture bruising
        avulsion amputation deformity bone""",
        """esi_2_danger_zone_fever_tachycardia esi_2_danger_zone_low_oxygen_saturation esi_2_danger_zone_tachycardia
        esi_2_danger_zone_tachypnea""",
    ),
    _Complaint(
        "chấn thương đầu, cổ, lưng",
        "head_injury head_trauma neck_injury neck_wound back_injury back_wound scalp_wound spinal_injury",
        "esi_2_extreme_worsening_pain",
    ),
    _Complaint(
        "bỏng, tổn thương do nhiệt",
        "burn burning thermal inhalation hyperthermia hypothermia overheated heat_exposure cold_exposure",
        """esi_1_thermal_circulatory_failure esi_1_thermal_critical_hypoxemia
        esi_1_thermal_unresponsive_airway_risk""",
    ),
    _Complaint(
        "thần kinh",
        """neurologic headache seizure syncope dizziness vertigo weakness paralysis numbness tingling paresthesia
        sensory mental confusion disorientation consciousness unresponsiveness coma lethargy drowsiness memory
        speech language ataxia gait balance coordination tremor""",
        """esi_2_hypotension_with_multiple_resources esi_2_hypoxemia_with_multiple_resources
        esi_2_marked_tachycardia_with_multiple_resources esi_2_marked_tachypnea_with_multiple_resources""",
    ),
    _Complaint(
        "tai mũi họng",
        """ent ear hearing tinnitus mastoid postauricular nasal nose nosebleed epistaxis runny_nose sinus smell throat
        tonsillar voice hoarseness swallowing dysphagia odynophagia drooling stridor neck_swelling""",
        "esi_2_hyperthermia_tachycardia_danger_zone esi_2_hypoxemia_danger_zone esi_2_marked_tachypnea_danger_zone",
    ),
    _Complaint(
        "nhiễm trùng",
        "fever chills infection sepsis septic abscess pus purulent red_streaking",
        """esi_1_extreme_bradycardic_collapse esi_2_danger_zone_hypotension_v3 esi_2_danger_zone_hypoxemia_v3
        esi_2_tachycardia_with_hypotension esi_2_tachypnea_with_hypotension
        esi_2_worsening_infection_with_hypoxemia esi_2_worsening_infection_with_tachycardia""",
    ),
    _Complaint(
        "ngộ độc",
        "poisoning toxic intoxication ingestion overdose envenomation inhalation withdrawal suicide_attempt",
        """esi_1_extreme_bradyrespiration esi_1_extreme_hypotension esi_1_respiratory_failure_with_hypoxemia
        esi_1_severe_hypoxemia""",
    ),
    _Complaint(
        "tiết niệu, sinh dục",
        """urinary urine urination dysuria hematuria anuria oliguria nocturia renal_colic flank suprapubic groin
        genitourinary genital urethral vaginal vulvar penile scrotal testicular testicle priapism nephrostomy""",
        "esi_2_danger_zone_high_fever_tachycardia",
    ),
)

_WRITTEN_FOR = {f"atom:{name}": complaint for complaint in _COMPLAINTS for name in complaint.criteria.split()}
_NAMES_IT = {
    complaint.label: re.compile(rf"(?:^|[_:])(?:{'|'.join(complaint.words.split())})(?:_|$)") for complaint in _COMPLAINTS
}


def written_for(atom_id: str) -> str | None:
    """The complaint the criterion's sentence is about, or ``None`` when it is for anybody."""
    complaint = _WRITTEN_FOR.get(atom_id)
    return complaint.label if complaint else None


def fits(atom_id: str, session: Session) -> bool:
    """Whether the criterion is for anybody, or for a complaint this case has."""
    label = written_for(atom_id)
    if label is None:
        return True
    said = [*session.concepts, *(fact_id for fact_id, value in session.facts.items() if value == "YES")]
    return any(_NAMES_IT[label].search(name) for name in said)


def ids_to_cite(atom_ids: Iterable[str], session: Session) -> list[str]:
    """The criteria to show as grounds: those that fit the case, or all of them when none does."""
    proven = list(atom_ids)
    return [atom_id for atom_id in proven if fits(atom_id, session)] or proven
