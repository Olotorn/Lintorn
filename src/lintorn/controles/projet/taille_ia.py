# Lintorn
"""Taille des fichiers IA : l'assistant lit-il encore TOUT ce qu'on lui écrit ?

Un fichier d'instructions qui grossit ne casse rien de visible : passé la
limite de son lecteur, la fin est coupée, ou n'est plus chargée au démarrage,
et l'assistant suit des règles dont il n'a lu que le début. Le contrôle
prévient avant, dès `SEUIL` de la limite.

Seules comptent les limites PUBLIÉES par l'éditeur de l'assistant. Un fichier
dont le lecteur n'en annonce aucune (GEMINI.md, CONVENTIONS.md, un fichier
ajouté par `fichiers_ia`) est nommé « sans limite publiée », jamais mesuré
contre un chiffre inventé.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from ... import chemins, config
from ...base import Resultat, lien
from . import memoire_ia

TITRE = "Taille des fichiers IA"

# À partir de quelle part de la limite on prévient.
SEUIL = 0.8

_DOC_CLAUDE = "https://code.claude.com/docs/en/memory"
_DOC_CODEX = "https://developers.openai.com/codex/guides/agents-md"
_DOC_COPILOT = ("https://docs.github.com/en/copilot/how-tos/use-copilot-agents/"
                "request-a-code-review/use-code-review")
_DOC_CURSOR = "https://docs.cursor.com/context/rules"

_COUPE_CLAUDE = ("à la racine, Claude Code prévient à chaque démarrage ; "
                 "dans un sous-dossier, il n'en lit que le début")

# (motif, lecteur, unité, plafond, ce qui arrive au-delà, source)
#
# Le motif suit la forme de `fichiers_ia` : un NOM se reconnaît partout, un
# CHEMIN depuis la racine ou depuis n'importe quel sous-projet.
#
# ⚠️ L'unité est celle du LECTEUR : Claude Code compte des signes (`wc -m`),
# Codex des octets. Un texte accentué pèse plus d'octets que de signes : le
# mesurer en signes laisserait passer un AGENTS.md français déjà tronqué.
#
# Claude Code : 40 000 signes avec une fenêtre de 200 000 jetons, davantage
# avec la fenêtre d'un million. On retient la plus petite, celle de tous.
LIMITES = [
    ("CLAUDE.md", "Claude Code", "signes", 40_000, _COUPE_CLAUDE, _DOC_CLAUDE),
    (".claude/rules/*.md", "Claude Code", "signes", 40_000,
     "une règle chargée à la demande n'est lue que jusque-là", _DOC_CLAUDE),
    # Codex compte TOUTE la chaîne, de la racine au dossier de travail : deux
    # AGENTS.md sous la limite chacun peuvent la dépasser ensemble.
    ("AGENTS.md", "Codex", "octets", 32 * 1024,
     "Codex cesse de lire, pour toute la chaîne des AGENTS.md", _DOC_CODEX),
    (".github/copilot-instructions.md", "Copilot (revue de code)", "signes", 4_000,
     "la revue de code de Copilot ignore la suite", _DOC_COPILOT),
    (".cursorrules", "Cursor", "lignes", 500,
     "Cursor conseille de découper au-delà", _DOC_CURSOR),
]

# L'index de la mémoire : Claude Code n'en charge que le début, 200 lignes ou
# 25 Ko, la première limite atteinte. « 25KB » sans plus de précision : on
# retient 25 000 octets, la lecture qui prévient le plus tôt.
_COUPE_INDEX = "Claude Code ne charge plus la suite au démarrage"
LIMITES_INDEX = [
    ("Claude Code", "lignes", 200, _COUPE_INDEX, _DOC_CLAUDE),
    ("Claude Code", "octets", 25_000, _COUPE_INDEX, _DOC_CLAUDE),
]


class Mesure(NamedTuple):
    nom: str            # tel qu'on le montre : depuis la racine, ou « MEMORY.md (memoire) »
    du_depot: bool      # l'index de la mémoire vit hors du dépôt : aucun push ne le porte
    valeur: int
    plafond: int
    unite: str
    lecteur: str
    effet: str
    source: str
    note: str = ""

    @property
    def part(self) -> float:
        return self.valeur / self.plafond

    def chiffres(self) -> str:
        return (f"{_nombre(self.valeur)} / {_nombre(self.plafond)} {self.unite}, "
                f"{round(100 * self.part)} %")


def _nombre(valeur: int) -> str:
    return f"{valeur:,}".replace(",", " ")


def _mesurer(texte: str, brut: bytes, unite: str) -> int:
    if unite == "octets":
        return len(brut)
    if unite == "lignes":
        return len(texte.splitlines())
    return len(texte)


def _lire(fichier: Path) -> tuple[str, bytes] | None:
    try:
        brut = fichier.read_bytes()
    except OSError:
        return None
    return brut.decode("utf-8", errors="replace"), brut


def controle_taille_ia() -> Resultat:
    """Consultatif, ne bloque jamais : un fichier trop long se raccourcit, il n'est pas faux."""
    lus: dict[Path, tuple[str, bytes]] = {}
    illisibles: list[str] = []
    for fichier in config.DOCS_IA:
        contenu = _lire(fichier)
        if contenu is None:
            illisibles.append(chemins.relatif(fichier))
        else:
            lus[fichier] = contenu

    index = config.MEMOIRE_IA / config.INDEX_MEMOIRE if config.MEMOIRE_IA else None
    contenu_index = _lire(index) if index is not None and index.is_file() else None
    nom_index = f"{config.INDEX_MEMOIRE} (memoire)"
    if index is not None and index.is_file() and contenu_index is None:
        illisibles.append(nom_index)

    if not lus and contenu_index is None and not illisibles and not config.IA_NON_SUPPORTEES:
        return Resultat(TITRE, "INDISPONIBLE",
                        f"aucun fichier d'instructions IA ({', '.join(config.FICHIERS_IA)})"
                        " ni index de memoire - rien a mesurer", bloquant=False)

    mesures: list[Mesure] = []
    sans_limite: list[str] = []
    agents = {f.parent: len(brut) for f, (_, brut) in lus.items() if f.name.lower() == "agents.md"}
    for fichier, (texte, brut) in lus.items():
        relatif = chemins.relatif(fichier)
        limites = [limite for limite in LIMITES if config.correspond_au_motif(relatif, limite[0])]
        if not limites:
            sans_limite.append(relatif)
        for motif, lecteur, unite, plafond, effet, source in limites:
            valeur, note = _mesurer(texte, brut, unite), ""
            if motif == "AGENTS.md":
                # Ce que Codex a déjà lu en arrivant ici : lui, et ceux au-dessus.
                valeur = sum(taille for dossier, taille in agents.items()
                             if fichier.parent.is_relative_to(dossier))
                if valeur != len(brut):
                    note = "avec les AGENTS.md des dossiers au-dessus"
            mesures.append(Mesure(relatif, True, valeur, plafond, unite, lecteur, effet, source, note))

    if contenu_index is not None:
        texte, brut = contenu_index
        mesures += [Mesure(nom_index, False, _mesurer(texte, brut, unite), plafond,
                           unite, lecteur, effet, source)
                    for lecteur, unite, plafond, effet, source in LIMITES_INDEX]

    resultat = _verdict(mesures, sans_limite, illisibles, config.IA_NON_SUPPORTEES)
    return memoire_ia._annoncer_ressemblance(resultat) if contenu_index is not None else resultat


def _verdict(mesures: list[Mesure], sans_limite: list[str], illisibles: list[str],
             non_supportees: list[tuple[str, str]]) -> Resultat:
    suite = []
    if non_supportees:
        assistants = sorted({assistant for _, assistant in non_supportees})
        suite.append(f"{', '.join(assistants)} : pas encore supporte par Lintorn "
                     f"({len(non_supportees)} fichier(s))")
    if sans_limite:
        suite.append(f"{len(sans_limite)} sans limite publiee ({', '.join(sans_limite[:3])}"
                     f"{', ...' if len(sans_limite) > 3 else ''})")
    if illisibles:
        suite.append(f"{len(illisibles)} ILLISIBLE(S) ({', '.join(illisibles[:3])})")

    # Une ligne par fichier : sa limite la plus proche (l'index en a deux).
    plus_proche: dict[str, Mesure] = {}
    for mesure in mesures:
        if mesure.nom not in plus_proche or mesure.part > plus_proche[mesure.nom].part:
            plus_proche[mesure.nom] = mesure
    lignes = sorted(plus_proche.values(), key=lambda m: m.part, reverse=True)
    depasses = [m for m in lignes if m.part >= 1]
    proches = [m for m in lignes if SEUIL <= m.part < 1]

    detail = []
    for m in lignes:
        etat = "**DEPASSE**" if m.part >= 1 else "**bientot sature**" if m.part >= SEUIL else "ok"
        nom = lien(m.nom) if m.du_depot else f"`{m.nom}`"
        note = f", {m.note}" if m.note else ""
        detail.append(f"- {nom} : {m.chiffres()}{note} ({m.lecteur}), {etat}")
        if m.part >= SEUIL:
            detail.append(f"  > au-delà : {m.effet}")
    if depasses or proches:
        detail += [
            "",
            "Pour alléger : garder dans ce fichier ce qui sert à chaque session, et",
            "déplacer le reste là où l'assistant ne le lit qu'au besoin (pour Claude",
            "Code : un CLAUDE.md par sous-dossier, ou `.claude/rules/` avec `paths`).",
        ]
    if sans_limite:
        detail += ["", "Sans limite publiée par leur lecteur, donc non mesurés : "
                   + ", ".join(f"`{nom}`" for nom in sans_limite)]
    if illisibles:
        detail += ["", "ILLISIBLES, donc non mesurés : " + ", ".join(f"`{nom}`" for nom in illisibles)]
    if non_supportees:
        detail += ["", "**Pas encore supportés par Lintorn** : il ne les lit pas comme des consignes",
                   "d'assistant, donc ni leur taille ni les règles qu'ils énoncent ne sont contrôlées.", ""]
        detail += [f"- {lien(relatif)} ({assistant})" for relatif, assistant in non_supportees]
    if not lignes:
        # Rien n'a été comparé à une limite : un OK dirait « tout tient » sur
        # des fichiers que personne n'a mesurés.
        return Resultat(TITRE, "INDISPONIBLE", "rien de mesure - " + ", ".join(suite),
                        "\n".join(detail).strip(), bloquant=False, detail_markdown=True)
    detail += ["", "Les limites, telles que chaque éditeur les publie :",
               *(f"- {source}" for source in sorted({m.source for m in lignes}))]

    # Le focus du push : un CLAUDE.md poussé alors qu'il frôle sa limite le dit.
    fichiers = {m.nom: m.chiffres() for m in depasses + proches if m.du_depot}

    a_surveiller = len(depasses) + len(proches)
    if depasses:
        resume = f"{depasses[0].nom} DEPASSE sa limite ({depasses[0].chiffres()})"
        statut = "ALERTE"
    elif proches:
        resume = f"{proches[0].nom} bientot sature ({proches[0].chiffres()})"
        statut = "VERIF"
    else:
        resume = (f"{len(lignes)} fichier(s) mesure(s), le plus rempli : "
                  f"{lignes[0].nom} ({lignes[0].chiffres()})")
        # Un fichier qu'on n'a pas pu lire n'est pas un fichier qui tient.
        statut = "VERIF" if illisibles else "OK"
    if a_surveiller > 1:
        resume += f", {a_surveiller - 1} autre(s) a surveiller"
    if suite:
        resume += " - " + ", ".join(suite)

    return Resultat(TITRE, statut, resume, "\n".join(detail),
                    bloquant=False, detail_markdown=True, fichiers=fichiers)
