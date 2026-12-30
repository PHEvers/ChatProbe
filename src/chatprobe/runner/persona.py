"""Structured customer prompts with a literal opening and compatible free-text input."""

import re
from dataclasses import dataclass
from unicodedata import normalize


HEADINGS = {
    "CARACTERISTICAS DO CLIENTE": "profile",
    "RELATO INICIAL": "opening",
    "FRASES DE CONTEXTUALIZACAO": "context",
}


@dataclass(frozen=True)
class CustomerScenario:
    opening: str
    instructions: str


def customer_scenario(prompt):
    sections = {}
    current = None
    for line in prompt.splitlines(keepends=True):
        label, separator, inline = line.partition(":")
        folded = normalize("NFKD", label).encode("ascii", "ignore").decode().strip().upper()
        heading = HEADINGS.get(folded) if separator else None
        if heading:
            if heading in sections:
                return None
            current = heading
            sections[current] = [inline.lstrip(" \t")] if inline.strip() else []
        elif current:
            sections[current].append(line)
        elif line.strip():
            return None
    opening = "".join(sections.get("opening", ())).strip("\r\n")
    if not opening.strip() or not {"profile", "opening", "context"} <= sections.keys():
        return None
    context = "".join(sections["context"]).strip()
    context = re.sub(r"(?m)^\s*(\d+)\.\s*", r"\1. ", context)
    profile = "".join(sections["profile"]).strip()
    return CustomerScenario(opening, (
        f"Perfil do cliente (mantenha durante toda a conversa):\n{profile}\n\n"
        f"Relato inicial já definido pelo cenário:\n{opening}\n\n"
        "Use os fatos abaixo quando forem pertinentes à pergunta ou orientação do chatbot. "
        "Adapte a linguagem ao perfil, preserve os fatos e não invente informações contraditórias. "
        "Não envie a lista em sequência.\n"
        f"{context}"
    ))
