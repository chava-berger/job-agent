"""The guardrails: generated text may never introduce facts that are not in the profile."""

from app.schemas import Experience, Keyword, ProfileData
from app.services.grounding import violations
from app.services.tailoring import TailoredResumeLLM, TailoredRole, assemble_tailored
from app.services.textutil import normalize, profile_text

PROFILE = ProfileData(
    summary="Backend developer with 4 years of Python experience.",
    skills=["Python", "PostgreSQL", "Docker"],
    experience=[Experience(title="Backend Developer", company="Alpha", start="2021", end="Present",
                           bullets=["Built REST APIs in Python", "Improved query speed by 40%"])],
)
KW = [Keyword(term="Python"), Keyword(term="Kubernetes"), Keyword(term="Kafka", importance="preferred")]


def test_violations_detects_new_numbers_and_skills():
    ptext = profile_text(PROFILE)
    norm = normalize(ptext)
    assert violations("Built REST APIs in Python", ptext, KW, norm) == []
    assert violations("Improved query speed by 40%", ptext, KW, norm) == []
    v = violations("Improved speed by 70% using Kubernetes", ptext, KW, norm)
    assert any("70" in x for x in v) and any("Kubernetes" in x for x in v)


def test_assemble_drops_invented_content():
    llm_out = TailoredResumeLLM(
        headline="Backend Developer",
        summary="Backend developer with 10 years of Kubernetes experience.",
        experience=[TailoredRole(index=0, bullets=["Designed Python REST APIs", "Ran Kafka clusters at scale"])],
        skills=["Kubernetes", "Python", "Docker"],
    )
    out, warnings = assemble_tailored(PROFILE, llm_out, KW)
    assert out.summary == PROFILE.summary  # invented summary rejected
    assert out.experience[0].bullets == ["Designed Python REST APIs"]
    assert out.skills[:2] == ["Python", "Docker"] and "Kubernetes" not in out.skills
    assert out.experience[0].company == "Alpha" and out.experience[0].start == "2021"
    assert len(warnings) >= 3
