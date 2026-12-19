"""Hebrew <-> English profile translation (requires an AI provider)."""

from app.llm import LLM
from app.schemas import ProfileData

SYSTEM = """Translate this resume profile faithfully into {target}.
- Translate meaning only; never add, remove or embellish facts.
- Keep names of companies, products and technologies in their common form (e.g. Python, Google stays as is).
- Keep dates, numbers, emails, phones and links exactly as they are.
- Use natural, professional resume language in {target}."""


def translate_profile(profile: ProfileData, target: str, llm: LLM) -> tuple[ProfileData, list[str]]:
    name = "Hebrew" if target == "he" else "English"
    result = llm.structured(purpose=f"translate_{target}", model=llm.writing_model,
                            system=SYSTEM.format(target=name), prompt=profile.model_dump_json(indent=1),
                            output=ProfileData, max_tokens=16000)
    warnings: list[str] = []
    # Contact details and dates never change in translation.
    result.contact.email = profile.contact.email
    result.contact.phone = profile.contact.phone
    result.contact.links = profile.contact.links
    if len(result.experience) != len(profile.experience):
        warnings.append("מספר התפקידים בתרגום שונה מהמקור. התרגום נדחה.")
        return profile, warnings
    for src, dst in zip(profile.experience, result.experience, strict=True):
        dst.start, dst.end = src.start, src.end
    if len(result.education) == len(profile.education):
        for src, dst in zip(profile.education, result.education, strict=True):
            dst.start, dst.end = src.start, src.end
    return result, warnings
