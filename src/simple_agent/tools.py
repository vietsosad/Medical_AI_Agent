"""Phase A tool implementations: the model's only way to read or change session
state. Every mutation is validated against the corpus here, in code -- the
model can request a concept/fact by ID but this module decides whether that ID
is real, whether a value satisfies its schema, and whether a concept candidate
is confident enough to record without asking the patient to disambiguate.

Write authority (plan P0-03, 17/12/2026). A model write is refused, with a
``code`` and no state change, when:

- ``TURN_FINISHED``: ``finish_turn`` was already called (a second call too);
- ``CLINICIAN_ONLY``: the field is assessed by clinical staff -- resource
  count, airway, mental status... -- and is never taken from the conversation;
- ``NOT_GRANTED``: nothing this turn offered that field: it is not the pending
  question, a gate field, the self-safety field under a safety screen, a field
  already described for this subject, a field of an asserted concept, or one a
  search returned. A guessed ID is not grounds to write.
- ``NOT_STATED``: the value says "no" or "not known" and no word of the
  patient's message can say so. Silence stays open. The same code refuses a
  finding that only shares a word with what was said (misreadings.py).

The agent's own deterministic writes -- recovering a dropped measurement or
concept, the pre-ask check -- go through ``system_record_*``: they run after
the model's turn has finished and are not bound by its grant, but they can
never write a clinician-only field either, and the audit log names them
``actor: system`` with their source.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import Callable
from typing import Any

import numpy as np

from .corpus import Corpus, cosine_scores, reciprocal_rank_fusion, tokenize, validate_fact
from .decision import atom_status, decision_facts, gate_satisfied, retrieve_atoms, retrieve_fact_targets_scored
from .misreadings import misreading
from .session import Session

logger = logging.getLogger(__name__)

# Below this cosine score an embedding "match" is treated as noise, not a
# candidate. Calibrated against measured baselines in data/siu: random
# unrelated concept pairs already sit at a median cosine of ~0.38 (p5 ~0.26)
# with this embedding model, and even a non-clinical sentence like "hôm nay
# trời đẹp quá" scores ~0.40 against its best-matching concept -- 0.20 let
# essentially everything through.
MIN_RELEVANT_SCORE = 0.40
# How many candidates besides the exact aliases are returned to the model.
EMBEDDING_CANDIDATES = 5
# How many hits of the meaning ranking and of the keyword ranking take part in
# the fusion -- wider than the final count, so that a concept both rankings
# place in the middle can still rise above one that only a single ranking likes.
EMBEDDING_POOL_SIZE = 30
# A concept found by its words alone must still be this near in meaning. Lower
# than MIN_RELEVANT_SCORE because the shared words are evidence of their own;
# without it, "trời đẹp quá" pulls in whatever label happens to share a word.
MIN_KEYWORD_SCORE = 0.35
# Closeness for the ambiguity flag = semantic cosine + this weight * the share
# of the query's words the concept's labels use. The order of the candidates
# comes from rank fusion instead (see _rank_concepts); ranks cannot say how
# near two candidates are to each other.
LEXICAL_OVERLAP_WEIGHT = 0.20
# Ambiguity is judged against the #1 candidate only (not chained adjacent
# pairs, which let a middling match drag in everything near it transitively),
# as a *relative* fraction of the top score -- fixed absolute gaps like the
# old 0.03 don't account for how compressed scores are for a given query.
AMBIGUITY_RELATIVE_MARGIN = 0.04

# How many concepts/fact_targets prime_proactive_candidates surfaces
# unconditionally in get_session_state, every turn -- tighter than the
# on-demand tools' own limits (EMBEDDING_CANDIDATES=5,
# FACT_TARGET_RETRIEVAL_LIMIT=10) since this is unconditional payload on
# every turn, not something the model explicitly asked for.
PROACTIVE_CONCEPT_LIMIT = 4
PROACTIVE_FACT_TARGET_LIMIT = 6
# How many recent session.history turns feed the query -- see
# prime_proactive_candidates. A lone current-turn message loses whatever
# topic an earlier turn established (measured live: "rát lắm nó làm tôi đau
# và lan rộng 1mm" alone scores burn_extent_estimate at 0.41, *below*
# threshold, competing with unrelated fields like chest_pain_radiation;
# prefixed with the turn that established "tôi bị bỏng", it scores 0.47).
PROACTIVE_HISTORY_WINDOW = 4


def _looks_like_a_question(text: str) -> bool:
    """True if ``text`` reads like a question addressed to the patient, not a fact they stated.

    Cheap deterministic guard for a real failure mode: Phase A occasionally
    composes the question it was about to ask and passes that same text into
    record_fact/record_qualitative_observation, which happily accepts any
    non-empty string -- silently recording a fabricated "observation" that
    is actually the assistant's own words, not anything the patient said.
    """
    stripped = text.strip().rstrip("\"'”’")
    return stripped.endswith(("?", "？"))


#: Refusal codes of a write outside the model's authority (module docstring).
REFUSED_TURN_FINISHED = "TURN_FINISHED"
REFUSED_CLINICIAN_ONLY = "CLINICIAN_ONLY"
REFUSED_NOT_GRANTED = "NOT_GRANTED"
AUTHORITY_REFUSALS = frozenset({REFUSED_TURN_FINISHED, REFUSED_CLINICIAN_ONLY, REFUSED_NOT_GRANTED})
#: Refusal code of a "no" the patient did not say, or of a finding their words do not state.
REFUSED_NOT_STATED = "NOT_STATED"
_SAYS_NO_OR_NOT_KNOWN = frozenset({"NO", "NONE", "ABSENT", "UNKNOWN"})
_CAN_SAY_NO = re.compile(
    r"(?<!\w)(?:không|khong|khg|kg|ko|k|hông|hong|hổng|hỏng|hok|hem|chưa|chua|chẳng|chả|đâu|no"
    r"|hết|het|khỏi|dứt|ngừng|ngưng|cầm|bình thường|binh thuong|bt|vẫn|tỉnh|ổn|khoẻ|khỏe|khoe|tốt|đều)(?!\w)",
    re.IGNORECASE,
)
#: "Not well": a "không" that complains instead of denying.
_NOT_WELL = re.compile(
    r"(?<!\w)(?:không|khong|ko|k|hông|hong|chẳng|chả|chưa)\s+(?:được\s+|đc\s+)?"
    r"(?:khoẻ|khỏe|khoe|ổn|thoải mái|bình thường|binh thuong)(?!\w)",
    re.IGNORECASE,
)
SELF_SAFETY_FACT_ID = "fact_target:self_safety_status"

#: Why ``finish_turn`` was sent back (complaint_reminder).
NO_COMPLAINT_RECORDED = "NO_COMPLAINT_RECORDED"
_CLAUSE_END = re.compile(r"[.,;!?\n]+")
#: A shorter message that names no problem is simply asked about. Sent back too,
#: "tôi không biết nữa" became the complaint "confusion" (24/12/2026).
REMINDER_MIN_WORDS = 12
#: At most this many clauses of a message are looked up, each showing this many concepts.
REMINDER_CLAUSES = 8
REMINDER_CONCEPTS_PER_CLAUSE = 3

_TOOL_METHODS = {
    "get_session_state",
    "search_clinical_concepts",
    "search_fact_targets_for_concepts",
    "search_fact_targets_for_text",
    "search_protocol_atoms",
    "record_concept",
    "record_fact",
    "record_facts",
    "record_qualitative_observation",
    "mark_fact_unknown",
    "finish_turn",
}


class AgentToolbox:
    """Binds one turn's ``Corpus`` + ``Session`` to the tool functions."""

    def __init__(self, corpus: Corpus, session: Session, embed: Callable[[str], np.ndarray]) -> None:
        self.corpus = corpus
        self.session = session
        self.embed = embed
        # IDs actually surfaced by a search_* call this turn (or already part
        # of the session) -- record_concept refuses anything else, so the model
        # cannot invent a concept id it merely guessed at.
        self.seen_concept_ids: set[str] = set(session.concepts)
        self.outcome: dict[str, Any] | None = None
        self.finished = False
        # Populated once per turn by prime_proactive_candidates (see that
        # method) and read by get_session_state -- concepts/fact_targets
        # relevant to the conversation so far, surfaced unconditionally
        # instead of waiting for the model to remember to search for them.
        self.proactive_concepts: list[dict[str, Any]] = []
        self.proactive_fact_targets: list[dict[str, Any]] = []
        # Real (non-finish_turn) tool dispatches so far this turn -- see
        # deepagent_understanding.py's _run() for why this lives here as a
        # plain instance attribute rather than a ContextVar. LangGraph runs
        # each tool call in its own task/context copy, so a ContextVar
        # mutated inside one dispatch is never visible to the next one
        # (confirmed live: a traced ContextVar-based counter stayed at 1 for
        # all 12 real dispatches of one real turn -- the budget was never
        # actually enforced). This object, though, is the same instance
        # retrieved via _toolbox_ctx.get() on every call this turn, so
        # mutating its own attribute works correctly.
        self.real_dispatch_count = 0
        # Set by the agent when the deterministic emergency screen found
        # self-harm wording in the patient's turns (agent._self_harm_signal);
        # surfaced in get_session_state as "safety_screen".
        self.safety_screen: dict[str, str] | None = None
        # fact_target ids a search returned to the model this turn: part of
        # what it may write (see granted_fact_ids).
        self.surfaced_fact_ids: set[str] = set()
        # finish_turn is sent back at most once a turn (see complaint_reminder).
        self.complaint_reminded = False

    def dispatch(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name not in _TOOL_METHODS:
            result = {"ok": False, "error": f"Unknown tool {name!r}."}
            logger.debug("TOOL %s(%s) -> %s", name, arguments, result)
            return result
        method = getattr(self, name)
        result = self.complaint_reminder(arguments) if name == "finish_turn" else None
        if result is None:
            try:
                result = method(**arguments)
            except TypeError as exc:
                result = {"ok": False, "error": f"Bad arguments for {name}: {exc}"}
        self._log(name, arguments, result, actor="model")
        return result

    def _log(self, name: str, arguments: dict[str, Any], result: dict[str, Any], *, actor: str, source: str | None = None) -> None:
        entry: dict[str, Any] = {"tool": name, "arguments": arguments, "result": result, "actor": actor}
        if source:
            entry["source"] = source
        self.session.tool_log.append(entry)
        self.session.turn_tool_log.append(dict(entry))
        logger.debug(
            "TOOL[%s] %s(%s) -> %s",
            actor, name, json.dumps(arguments, ensure_ascii=False, default=str), json.dumps(result, ensure_ascii=False, default=str),
        )

    # -- authority ----------------------------------------------------------

    def granted_fact_ids(self) -> set[str]:
        """The fact targets the model may write this turn (module docstring)."""
        session = self.session
        granted = set(self.surfaced_fact_ids) | set(self.corpus.gate_fact_ids)
        if session.last_question:
            granted.add(session.last_question)
        if self.safety_screen:
            granted.add(SELF_SAFETY_FACT_ID)
        granted |= set(session.facts) | set(session.qualitative_observations) | set(session.unknown_facts)
        for concept_id in session.concepts:
            granted.update(self.corpus.facts_for_concept.get(concept_id, []))
        return granted

    def _clinician_only_refusal(self, fact_target_id: str) -> dict[str, Any] | None:
        target = self.corpus.fact_by_id.get(fact_target_id)
        if target is None or target.get("reporting_style", "CLINICIAN_ONLY") != "CLINICIAN_ONLY":
            return None
        return {
            "ok": False,
            "code": REFUSED_CLINICIAN_ONLY,
            "error": (
                f"{fact_target_id} is assessed by clinical staff and is never recorded from the conversation. "
                "Do not record, describe or mark it unknown; record what the patient said with a patient field."
            ),
        }

    def _finished_refusal(self) -> dict[str, Any] | None:
        if not self.finished:
            return None
        return {
            "ok": False,
            "code": REFUSED_TURN_FINISHED,
            "error": "finish_turn was already called: nothing more is recorded this turn.",
        }

    def _model_write_refusal(self, fact_target_id: str) -> dict[str, Any] | None:
        """Why the model may not write ``fact_target_id`` now, or None."""
        refusal = self._finished_refusal()
        if refusal is None and fact_target_id in self.corpus.fact_by_id:
            refusal = self._clinician_only_refusal(fact_target_id)
            if refusal is None and fact_target_id not in self.granted_fact_ids():
                refusal = {
                    "ok": False,
                    "code": REFUSED_NOT_GRANTED,
                    "error": (
                        f"{fact_target_id} was not offered this turn. Record only the pending question, a field "
                        "of an asserted concept, a gate field, or one returned by search_fact_targets_for_text / "
                        "search_fact_targets_for_concepts -- search first if the patient stated something new."
                    ),
                }
        return refusal

    # -- observation -----------------------------------------------------

    def get_session_state(self) -> dict[str, Any]:
        concepts = [
            {"concept_id": cid, "canonical_name": self.corpus.concept_by_id[cid]["canonical_name"]}
            for cid in self.session.concept_order
        ]
        facts = [
            {
                "fact_target_id": fid,
                "name": self.corpus.fact_by_id[fid]["name"],
                "value": value,
                # True when the recorded value is the literal "UNKNOWN" token: nobody
                # has actually described this fact yet, it is not settled. Distinct
                # from unknown_facts (an explicit "I don't know") -- this can still be
                # overwritten the moment the patient describes it, even outside the
                # pending question (see prompts.py's "Revisiting a fact already left
                # as UNKNOWN"). Without this flag it looks identical to a genuinely
                # resolved fact, and a later clear description of it is never recorded.
                "unconfirmed_unknown": value == "UNKNOWN",
            }
            for fid, value in self.session.facts.items()
        ]
        observations = [
            {
                "fact_target_id": fid,
                "observation": text,
                "needs_precise_number": fid in self.session.needs_precision,
            }
            for fid, text in self.session.qualitative_observations.items()
        ]
        unknown = [
            {"fact_target_id": fid, "name": self.corpus.fact_by_id[fid]["name"]}
            for fid in self.session.unknown_facts
        ]
        pending_value_schema = None
        if self.session.last_question:
            pending_target = self.corpus.fact_by_id.get(self.session.last_question)
            if pending_target:
                pending_value_schema = pending_target.get("value_schema")

        # See corpus.py's gate_fact_ids: every fact_target_id some OTHER
        # fact's gated_by depends on (e.g. facial_swelling_present gates
        # oral_swelling_location), listed here unconditionally -- every
        # turn, regardless of which concepts are currently active -- so a
        # patient volunteering one of these unprompted ("tôi bị sưng", out
        # of nowhere) can be recorded immediately instead of only being
        # discoverable once the system's own question selection happens to
        # reach a fact_target that needs it. Same {name, lay_terms,
        # value_schema, state} shape as search_fact_targets_for_concepts so
        # record_fact's value can match allowed_values on the first try.
        gate_facts = []
        for fid in sorted(self.corpus.gate_fact_ids):
            target = self.corpus.fact_by_id.get(fid)
            if target is None:
                continue
            if fid in self.session.facts:
                state = "known"
            elif fid in self.session.unknown_facts:
                state = "unknown"
            elif fid in self.session.qualitative_observations:
                state = "described_needs_precise_number" if fid in self.session.needs_precision else "described"
            else:
                state = "not_asked"
            gate_facts.append(
                {
                    "fact_target_id": fid,
                    "name": target["name"],
                    "lay_terms": target.get("lay_terms", ""),
                    "value_schema": target.get("value_schema"),
                    "state": state,
                }
            )

        safety_screen = None
        safety_target = self.corpus.fact_by_id.get("fact_target:self_safety_status")
        if self.safety_screen and safety_target:
            safety_id = safety_target["fact_target_id"]
            safety_screen = {
                "kind": "SELF_HARM",
                "matched_wording": self.safety_screen.get("matched_wording"),
                "fact_target": {
                    "fact_target_id": safety_id,
                    "name": safety_target["name"],
                    "lay_terms": safety_target.get("lay_terms", ""),
                    "value_schema": safety_target.get("value_schema"),
                    "state": (
                        "known" if safety_id in self.session.facts
                        else "unknown" if safety_id in self.session.unknown_facts
                        else "not_asked"
                    ),
                },
            }

        return {
            # Who "patient_concepts"/"known_facts"/etc. below currently
            # describe: the patient themself, or one specific other person
            # they're asking about (see record_concept's subject_label).
            "active_subject": {
                "type": self.session.subject_type,
                "label": self.session.subject_label or None,
            },
            "patient_concepts": concepts,
            "known_facts": facts,
            "qualitative_observations": observations,
            "unknown_facts": unknown,
            "pending_question_fact_target_id": self.session.last_question,
            # So the very turn that answers the pending question already has
            # the exact allowed_values/min/max in context, without needing a
            # separate search_fact_targets_for_concepts call first -- without
            # this, a clear direct answer (e.g. "tăng dần" for an enum whose
            # token is "GRADUAL") often only reaches
            # record_qualitative_observation, never record_fact, leaving the
            # fact permanently un-satisfiable for atom matching while also
            # permanently excluded from being asked again.
            "pending_question_value_schema": pending_value_schema,
            "gate_facts": gate_facts,
            # Non-null when the deterministic screen found self-harm wording in
            # the patient's turns; see prompts.py's "Self-harm wording".
            "safety_screen": safety_screen,
            # Computed once per turn by prime_proactive_candidates, from
            # recent conversation context -- see that method's docstring.
            # Concepts already recorded this session are excluded (nothing
            # to add); fact_targets are not (their "state" says whether
            # they're already known/unknown/described, same as
            # search_fact_targets_for_concepts's own results). record_concept
            # accepts any id listed here directly, no extra search call
            # needed first -- these have already been marked "seen".
            "proactive_concepts": self.proactive_concepts,
            "proactive_fact_targets": self.proactive_fact_targets,
            "awaiting_confirmation": self.session.confirmation_offered,
            "recent_conversation": [{"speaker": speaker, "text": text} for speaker, text in self.session.history],
        }

    def _rank_concepts(self, query: str) -> list[dict[str, Any]]:
        """Core of search_clinical_concepts, minus the seen_concept_ids side
        effect and the final [:12] cap -- shared with prime_proactive_candidates
        so both use identical ranking/ambiguity logic instead of two
        implementations drifting apart.

        Hybrid search: three rankings of the concepts -- by meaning (cosine),
        by the words a label shares with the query, and by labels said word for
        word -- fused by reciprocal rank. Every exact alias is kept, plus the
        best EMBEDDING_CANDIDATES of the rest."""
        exact = self.corpus.lexical_concepts(query)
        scores = cosine_scores(self.embed(query), self.corpus.concept_embeddings)
        cosine = {
            meta["concept_id"]: float(score) for meta, score in zip(self.corpus.concept_metadata, scores, strict=True)
        }
        by_meaning = [cid for cid in sorted(cosine, key=lambda cid: -cosine[cid]) if cosine[cid] >= MIN_RELEVANT_SCORE]
        by_words = [cid for cid in self.corpus.keyword_concepts(query) if cosine.get(cid, 0.0) >= MIN_KEYWORD_SCORE]
        fused = reciprocal_rank_fusion([by_meaning[:EMBEDDING_POOL_SIZE], by_words[:EMBEDDING_POOL_SIZE], exact])
        others = [cid for cid in fused if cid not in exact][:EMBEDDING_CANDIDATES]

        # Normalised by the QUERY's token count (recall), not the concept's: a
        # concept with many aliases has a large token vocabulary, and
        # normalising by that would dilute the bonus for exactly the
        # richly-described concepts we want it to reward.
        query_tokens = tokenize(query)
        closeness = {
            cid: cosine[cid]
            + LEXICAL_OVERLAP_WEIGHT
            * len(query_tokens & self.corpus.concept_tokens.get(cid, set()))
            / max(len(query_tokens), 1)
            for cid in others
        }
        # Ambiguity: measured against the closest candidate only (not chained
        # adjacent pairs, which let a middling match transitively drag in
        # everything near it), as a *relative* fraction of its closeness. A
        # curated corpus.distinguishes_from pair overrides this and is always
        # ambiguous, since that's an explicit authoring signal that two concepts
        # are commonly confused.
        ambiguous: set[str] = set()
        if others:
            closest = max(others, key=lambda cid: closeness[cid])
            for cid in others:
                if cid != closest and closeness[closest] - closeness[cid] <= AMBIGUITY_RELATIVE_MARGIN * closeness[closest]:
                    ambiguous |= {closest, cid}
                if any(other in self.corpus.distinguishes_from.get(cid, ()) for other in others if other != cid):
                    ambiguous.add(cid)

        ranked: list[dict[str, Any]] = []
        for cid in fused:
            candidate = {"concept_id": cid, "canonical_name": self.corpus.concept_by_id[cid]["canonical_name"]}
            if cid in exact:
                ranked.append(candidate | {"confidence": "EXACT_ALIAS"})
            elif cid in closeness:
                confidence = "AMBIGUOUS" if cid in ambiguous else "CONFIDENT"
                ranked.append(candidate | {"confidence": confidence, "score": round(cosine[cid], 3)})
        return ranked

    def search_clinical_concepts(self, query: str) -> dict[str, Any]:
        ordered = self._rank_concepts(query)
        self.seen_concept_ids.update(item["concept_id"] for item in ordered)
        return {"candidates": ordered[:12]}

    def prime_proactive_candidates(self) -> None:
        """Run once per turn, before the model makes any tool call (see
        deepagent_understanding.py's run_deepagent_understanding_loop) --
        surfaces concepts/fact_targets relevant to the conversation so far
        directly in get_session_state, instead of relying on the model to
        remember to call search_clinical_concepts/search_fact_targets_for_text
        itself. Real incident this fixes: across repeated live runs, the
        model never once called search_fact_targets_for_text even when a
        record_fact call had just failed with an unknown id right before --
        it consistently fell back to search_clinical_concepts (a tool it
        already uses constantly for everything else) instead of reaching for
        a less-familiar one, no matter how the latter's tool description was
        worded. A pull-based tool the model has to decide to call is
        measurably less reliable than information already placed in its
        context -- the existing gate_facts field (always present regardless
        of which concepts are active) works for exactly this reason.

        Query = recent session.history (already includes this turn's own
        message -- see agent.py's process_turn, which calls
        session.remember_turn("patient", message) before Phase A ever runs),
        not the current message alone: an isolated later-turn reply that
        doesn't repeat an earlier-established topic retrieves badly on its
        own (measured live: "rát lắm nó làm tôi đau và lan rộng 1mm" alone
        scores the right fact_target *below* the relevance threshold and
        surfaces unrelated ones instead; prefixed with the turn that
        established "tôi bị bỏng", it clears the threshold with margin).
        """
        recent = self.session.history[-PROACTIVE_HISTORY_WINDOW:]
        if not recent:
            return
        query = "\n".join(f"{speaker}: {text}" for speaker, text in recent)

        concept_candidates = [
            item for item in self._rank_concepts(query) if item["concept_id"] not in self.session.concepts
        ][:PROACTIVE_CONCEPT_LIMIT]
        self.seen_concept_ids.update(item["concept_id"] for item in concept_candidates)
        self.proactive_concepts = concept_candidates

        fact_hits = retrieve_fact_targets_scored(self.corpus, self.embed, query)
        self.proactive_fact_targets = [
            {**self._fact_target_result(target["fact_target_id"]), "score": round(score, 3)}
            for target, score in fact_hits[:PROACTIVE_FACT_TARGET_LIMIT]
        ]
        self.surfaced_fact_ids.update(item["fact_target_id"] for item in self.proactive_fact_targets)

    def _fact_target_state(self, fid: str) -> str:
        if fid in self.session.facts:
            return "known"
        if fid in self.session.unknown_facts:
            return "unknown"
        if fid in self.session.qualitative_observations:
            return "described_needs_precise_number" if fid in self.session.needs_precision else "described"
        return "not_asked"

    def _fact_target_result(self, fid: str) -> dict[str, Any]:
        target = self.corpus.fact_by_id[fid]
        return {
            "fact_target_id": fid,
            "name": target["name"],
            "reporting_style": target.get("reporting_style", "CLINICIAN_ONLY"),
            "lay_terms": target.get("lay_terms", ""),
            "severity_anchors": target.get("severity_anchors"),
            # Exposed so record_fact's value can be the exact token on
            # the first try, e.g. an enum fact_target's allowed_values
            # like "AROUND_UMBILICUS" -- without this, the model can
            # only guess free text from lay_terms (e.g. "quanh rốn" or
            # "around umbilicus"), which fails schema validation and
            # burns tool-call budget on retries.
            "value_schema": target.get("value_schema"),
            "state": self._fact_target_state(fid),
        }

    def search_fact_targets_for_concepts(self, concept_ids: list[str]) -> dict[str, Any]:
        valid_ids = [cid for cid in concept_ids if cid in self.corpus.concept_by_id]
        fact_ids = list(dict.fromkeys(fid for cid in valid_ids for fid in self.corpus.facts_for_concept.get(cid, [])))
        self.surfaced_fact_ids.update(fact_ids)
        return {"fact_targets": [self._fact_target_result(fid) for fid in fact_ids]}

    def search_fact_targets_for_text(self, text: str) -> dict[str, Any]:
        """Find fact_targets by embedding a phrase directly, bypassing the
        concept graph -- for a detail the patient stated that doesn't map to
        any concept already found this turn (see decision.py's
        retrieve_fact_targets_scored for why this exists and how the
        relevance threshold was calibrated). ``text`` should be the
        patient's own words (or close to them), not a made-up search term."""
        hits = retrieve_fact_targets_scored(self.corpus, self.embed, text)
        self.surfaced_fact_ids.update(target["fact_target_id"] for target, _score in hits)
        return {
            "fact_targets": [
                {**self._fact_target_result(target["fact_target_id"]), "score": round(score, 3)}
                for target, score in hits
            ]
        }

    def search_protocol_atoms(self, query: str) -> dict[str, Any]:
        atoms = retrieve_atoms(self.corpus, self.embed, query)
        facts = decision_facts(self.session, self.corpus)
        results = []
        for atom in atoms:
            contradicted, unmet = atom_status(atom, facts)
            status = "CONTRADICTED" if contradicted else ("SATISFIED" if not unmet else "MISSING_INFO")
            self.surfaced_fact_ids.update(unmet)
            results.append(
                {
                    "atom_id": atom["atom_id"],
                    "decision_point": atom.get("decision_point"),
                    "atom_type": atom.get("atom_type"),
                    "status": status,
                    "missing_fact_target_ids": unmet,
                }
            )
        return {"protocol_atoms": results}

    # -- mutation ----------------------------------------------------------

    def record_concept(
        self,
        concept_id: str,
        subject: str = "SELF",
        subject_label: str | None = None,
        status: str = "ASSERTED",
    ) -> dict[str, Any]:
        refusal = self._finished_refusal()
        if refusal is not None:
            return refusal
        return self._record_concept(concept_id, subject, subject_label, status)

    def system_record_concept(self, *, source: str, **arguments: Any) -> dict[str, Any]:
        """The agent's own recovery of a concept the model meant to record."""
        result = self._record_concept(**arguments)
        self._log("record_concept", arguments, result, actor="system", source=source)
        return result

    def _record_concept(
        self,
        concept_id: str,
        subject: str = "SELF",
        subject_label: str | None = None,
        status: str = "ASSERTED",
    ) -> dict[str, Any]:
        if concept_id not in self.corpus.concept_by_id:
            return {"ok": False, "error": f"Unknown concept_id {concept_id!r}."}
        if subject not in {"SELF", "OTHER_PERSON"}:
            return {"ok": False, "error": "subject must be SELF or OTHER_PERSON."}
        if status not in {"ASSERTED", "NEGATED"}:
            return {"ok": False, "error": "status must be ASSERTED or NEGATED."}

        label = (subject_label or "").strip()
        if subject == "OTHER_PERSON" and not label:
            # No label this call -- if we're already mid-triage for some
            # other person, assume this is still about them (the model need
            # not repeat subject_label on every follow-up call this turn).
            # Otherwise fall back to a generic phrase rather than rejecting
            # the call outright, which would burn tool-call budget.
            label = self.session.subject_label if self.session.subject_type == "OTHER_PERSON" else "người đó"

        refusal = self._misread_refusal(concept_id) if status == "ASSERTED" else None
        if refusal is not None:
            return refusal

        switched = self.session.switch_subject(subject, label)
        if switched:
            # Union, not replace: keep every concept_id search_clinical_concepts
            # actually returned earlier this same turn (still legitimately
            # "seen" regardless of which subject it ends up recorded for), and
            # additionally treat a resumed subject's own already-recorded
            # concepts as seen too, so the model isn't forced to re-search
            # something it already established for that person earlier.
            self.seen_concept_ids |= set(self.session.concepts)

        if status == "NEGATED":
            changed = self.session.negate_concept(concept_id)
            if changed:
                self.session.turn_negated_concepts.append(concept_id)
            return {"ok": True, "negated": concept_id, "subject": self.session.subject_type}

        if concept_id not in self.seen_concept_ids:
            return {
                "ok": False,
                "error": "Call search_clinical_concepts first; concept_id was not a returned candidate.",
            }
        changed = self.session.assert_concept(concept_id)
        if changed:
            self.session.turn_asserted_concepts.append(concept_id)
        return {
            "ok": True,
            "asserted": concept_id,
            "subject": self.session.subject_type,
            "subject_label": self.session.subject_label,
        }

    def record_fact(self, fact_target_id: str, value: Any) -> dict[str, Any]:
        refusal = self._model_write_refusal(fact_target_id) or self._silence_refusal(fact_target_id, value)
        if refusal is not None:
            return refusal
        return self._record_fact(fact_target_id, value)

    def _silence_refusal(self, fact_target_id: str, value: Any) -> dict[str, Any] | None:
        """Why this "no" (or "not known") may not be written, or None.

        "tôi thấy khó chịu trong người" was recorded as no pain, no fever, no
        dizziness and no trouble breathing (24/12/2026), and a fact that is
        recorded is never asked. The words are only checked for being able to
        say "no" at all; the pending question may be answered in any words.
        """
        if str(value).strip().upper() not in _SAYS_NO_OR_NOT_KNOWN or fact_target_id == self.session.last_question:
            return None
        said = self._last_patient_message()
        if not said or _CAN_SAY_NO.search(_NOT_WELL.sub(" ", said)):
            return None
        return {
            "ok": False,
            "code": REFUSED_NOT_STATED,
            "error": (
                "Nothing in the patient's message says no to this, or that they do not know. Silence is not an "
                "answer: leave it open, it is asked if it matters."
            ),
        }

    def _misread_refusal(self, item_id: str, value: Any = None) -> dict[str, Any] | None:
        """Why this finding is not what the patient's words say, or None. An answer to the pending question stands."""
        if item_id == self.session.last_question:
            return None
        reason = misreading(item_id, value, "\n".join(self._patient_messages()))
        return {"ok": False, "code": REFUSED_NOT_STATED, "error": reason} if reason else None

    def _patient_messages(self) -> list[str]:
        # Some keyboards send "ô" as two characters; the words looked for here are written as one.
        return [unicodedata.normalize("NFC", text) for speaker, text in self.session.history if speaker == "patient"]

    def _last_patient_message(self) -> str:
        return next(reversed(self._patient_messages()), "")

    def system_record_fact(self, fact_target_id: str, value: Any, *, source: str) -> dict[str, Any]:
        """The agent's own deterministic write: a recovery or a pre-ask check.

        Same validation as ``record_fact`` except the turn grant and the
        finished-turn rule, which bound only the model; a clinician-only field
        is out of reach here too.
        """
        result = self._clinician_only_refusal(fact_target_id) or self._record_fact(fact_target_id, value)
        self._log("record_fact", {"fact_target_id": fact_target_id, "value": value}, result, actor="system", source=source)
        return result

    def _record_fact(self, fact_target_id: str, value: Any) -> dict[str, Any]:
        target = self.corpus.fact_by_id.get(fact_target_id)
        if target is None:
            return {"ok": False, "error": f"Unknown fact_target_id {fact_target_id!r}."}
        if isinstance(value, str) and _looks_like_a_question(value):
            return {
                "ok": False,
                "error": (
                    "value looks like a question, not something the patient said. Only record what the patient "
                    "themselves stated; do not record a question you were about to ask them."
                ),
            }
        refusal = self._misread_refusal(fact_target_id, value)
        if refusal is not None:
            return refusal
        converted = validate_fact(target, value)
        if converted is None:
            schema = target.get("value_schema") or {}
            return {
                "ok": False,
                "error": "Value does not satisfy this fact target's schema.",
                "value_schema": schema,
            }
        # gated_by must already be satisfied -- nothing recorded so far
        # establishes the precondition this fact target presupposes (see
        # decision.py's gate_satisfied for the full two-path rule and the
        # incident this specific guard closes, added 2026-08-29): live
        # trace, a burn case with only concept:recent_burn/burn_injury
        # asserted, Phase A wrote fact_target:limb_function_status=NORMAL_USE
        # (gated on joint_pain_present==YES, never established, not a direct
        # target of either asserted concept) from a reply that actually
        # answered the pending pain_severity question -- the wrong,
        # ungated fact_target silently absorbed the reply and the real
        # pending question was left unresolved, then re-asked next turn
        # with different wording (looked to the patient like the same
        # question twice). Rejecting the write here, with a pointer back to
        # pending_question_fact_target_id, nudges the model to resolve the
        # fact that was actually asked instead.
        if not gate_satisfied(fact_target_id, self.session, self.corpus):
            return {
                "ok": False,
                "error": (
                    "This fact target's gated_by precondition is not established anywhere in this session yet "
                    "(neither the required prior fact nor an already-asserted concept that directly covers it), "
                    "so it should not be set from an unrelated reply. If the patient's message actually answers "
                    "session_snapshot's pending_question_fact_target_id, call record_fact/"
                    "record_qualitative_observation for that fact_target_id instead."
                ),
            }
        # DESCRIPTIVE_SEVERITY (pain_severity) must not be set or overwritten as a
        # side effect of an answer to some other fact target -- observed failure:
        # answering the abdominal_pain_character question with "đau nhói" also
        # silently reset an already-correct pain_severity=3 to 7, purely because
        # the word sounded intense, immediately satisfying an ESI-2 atom the
        # patient never actually described. Require this turn's own
        # record_qualitative_observation call for the SAME fact_target_id first,
        # so the model must ground the number in wording actually about severity.
        if (
            target.get("reporting_style") == "DESCRIPTIVE_SEVERITY"
            and fact_target_id not in self.session.turn_observations
        ):
            return {
                "ok": False,
                "error": (
                    "Call record_qualitative_observation for this fact_target_id first, with the patient's own "
                    "wording about severity/intensity specifically -- record_fact for a DESCRIPTIVE_SEVERITY "
                    "target cannot be set or changed based on an answer about something else (e.g. pain "
                    "character/location), only on wording that actually describes how bad it feels."
                ),
            }
        self.session.facts[fact_target_id] = converted
        self.session.qualitative_observations.pop(fact_target_id, None)
        self.session.unknown_facts.discard(fact_target_id)
        self.session.needs_precision.discard(fact_target_id)
        if fact_target_id not in self.session.turn_accepted_facts:
            self.session.turn_accepted_facts.append(fact_target_id)
        return {"ok": True, "recorded": converted}

    def record_facts(self, items: list[dict[str, Any]]) -> dict[str, Any]:
        """Same as calling record_fact once per item, in order, but in a
        single round trip -- exists purely to cut tool-call count when
        several facts are ready to record at once (a real information-dense
        message routinely resolves 3-4 facts in the same turn; that used to
        cost 3-4 separate round trips for no benefit, since each record_fact
        call is independent and stateless with respect to the others). One
        item's failure (bad id, schema mismatch, DESCRIPTIVE_SEVERITY
        ordering) does not block the rest -- each gets its own result,
        exactly as if called individually, so a failure can still be
        retried without redoing the ones that already succeeded."""
        results = []
        for item in items:
            try:
                result = self.record_fact(fact_target_id=item["fact_target_id"], value=item["value"])
            except (KeyError, TypeError) as exc:
                result = {"ok": False, "error": f"Bad item {item!r}: {exc}"}
            results.append({"fact_target_id": item.get("fact_target_id"), **result})
        return {"results": results}

    def record_qualitative_observation(self, fact_target_id: str, observation: str) -> dict[str, Any]:
        refusal = self._model_write_refusal(fact_target_id)
        if refusal is not None:
            return refusal
        target = self.corpus.fact_by_id.get(fact_target_id)
        if target is None:
            return {"ok": False, "error": f"Unknown fact_target_id {fact_target_id!r}."}
        text = (observation or "").strip()
        if not text:
            return {"ok": False, "error": "observation must be non-empty text."}
        if _looks_like_a_question(text):
            return {
                "ok": False,
                "error": (
                    "observation looks like a question, not something the patient said. Only record what the "
                    "patient themselves stated; do not record a question you were about to ask them."
                ),
            }
        self.session.qualitative_observations[fact_target_id] = text
        self.session.unknown_facts.discard(fact_target_id)
        # EXACT_MEASUREMENT (vitals) always needs a raw number. DESCRIPTIVE_SEVERITY
        # (pain_severity) also needs one -- its severity_anchors exist so the model
        # can map words to a number, but a vague description recorded here without a
        # matching record_fact call must not be treated as resolved: without this,
        # the fact silently drops out of `askable` (agent.py) forever unresolved,
        # and any atom gating on its threshold can never be satisfied even when the
        # true severity would have crossed it.
        if (
            target.get("reporting_style") in ("EXACT_MEASUREMENT", "DESCRIPTIVE_SEVERITY")
            and fact_target_id not in self.session.facts
        ):
            self.session.needs_precision.add(fact_target_id)
        if fact_target_id not in self.session.turn_observations:
            self.session.turn_observations.append(fact_target_id)
        return {"ok": True, "recorded": text}

    def mark_fact_unknown(self, fact_target_id: str) -> dict[str, Any]:
        refusal = self._model_write_refusal(fact_target_id)
        if refusal is not None:
            return refusal
        if fact_target_id not in self.corpus.fact_by_id:
            return {"ok": False, "error": f"Unknown fact_target_id {fact_target_id!r}."}
        self.session.unknown_facts.add(fact_target_id)
        self.session.needs_precision.discard(fact_target_id)
        return {"ok": True, "marked_unknown": fact_target_id}

    def complaint_reminder(self, arguments: dict[str, Any]) -> dict[str, Any] | None:
        """The answer to a model that ends a triage turn without any complaint, or None. Given once a turn.

        In 7 of 60 opening messages (24/12/2026) the model wrote down the
        numbers, or nothing, and finished: "thai 38 tuần, gò 8 phút một lần"
        was answered with a request to describe the symptoms. It now sees which
        concepts each clause resembles and decides again; if the message names
        no problem, its second finish_turn stands.
        """
        said = self._last_patient_message()
        if (
            self.complaint_reminded
            or self.finished
            or self.session.concepts
            or arguments.get("intent") == "NON_CLINICAL"
            or arguments.get("clarification")
            or arguments.get("patient_wants_to_stop")
            or len(said.split()) < REMINDER_MIN_WORDS
        ):
            return None
        clauses = [clause.strip() for clause in _CLAUSE_END.split(said) if len(clause.split()) >= 2]
        candidates = []
        for clause in clauses[:REMINDER_CLAUSES]:
            found = self._rank_concepts(clause)[:REMINDER_CONCEPTS_PER_CLAUSE]
            if found:
                candidates.append({"patient_said": clause, "concepts": found})
                self.seen_concept_ids.update(item["concept_id"] for item in found)
        if not candidates:
            return None
        self.complaint_reminded = True
        return {
            "ok": False,
            "code": NO_COMPLAINT_RECORDED,
            "error": (
                "No complaint is recorded yet, so the patient would be asked to describe everything again. If the "
                "message states a current problem of the patient or of the person they ask for, call record_concept "
                "for the one that names it best (no search needed, these ids are valid), then call finish_turn again. "
                "An age, a measurement, a general question, a hypothetical and someone else's story are not a "
                "complaint. If two candidates fit equally well, finish with a clarification; if the message states "
                "no current problem, call finish_turn again as you did."
            ),
            "candidates": candidates,
        }

    def finish_turn(
        self,
        intent: str = "TRIAGE",
        clarification: str | None = None,
        conversational_response: str | None = None,
        confirmed_ready: bool | None = None,
        patient_wants_to_stop: bool | None = None,
        retrieval_query: str | None = None,
    ) -> dict[str, Any]:
        refusal = self._finished_refusal()
        if refusal is not None:
            return refusal  # the first finish_turn's outcome stands
        self.outcome = {
            "intent": intent if intent in {"TRIAGE", "NON_CLINICAL"} else "TRIAGE",
            "clarification": clarification,
            "conversational_response": conversational_response,
            "confirmed_ready": confirmed_ready,
            "patient_wants_to_stop": bool(patient_wants_to_stop),
            # English clinical-register text for retrieve_atoms_scored's query
            # (see agent.py) -- replaces the old naive "concept labels + raw
            # Vietnamese message" join. None here just means Phase A didn't
            # provide one this turn; agent.py falls back to the last one
            # persisted on the session, and only to the old join as a last
            # resort (e.g. a test stub understanding_fn that never sets it).
            "retrieval_query": retrieval_query,
        }
        self.finished = True
        return {"ok": True}
