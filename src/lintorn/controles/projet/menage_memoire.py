# Lintorn
"""Ménage de la mémoire IA : depuis combien de push personne ne l'a relue en entier ?

Une mémoire qu'on ne relit pas garde ses erreurs : deux fiches se
contredisent, un fait périmé reste cru, l'index grossit. Chaque fiche peut
rester fraîche face au code et l'ensemble avoir vieilli.

Lintorn ne sait pas faire ce ménage : il faut comprendre ce que la mémoire
dit, pas seulement la lire. Il le rappelle, et c'est l'assistant qui le fait.
`lintorn menage` note qu'il est fait ; Lintorn le croit sur parole.
"""

from __future__ import annotations

import datetime
import subprocess

from ... import config
from ...base import Resultat, lire_etat
from ..outillage import hook_git

TITRE = "Menage memoire IA"

# La clé de `etat.json` où `lintorn menage` note son heure : l'état de CETTE
# machine, comme la mémoire de Claude, qui vit hors du dépôt.
CLE_ETAT = "dernier_menage_memoire"

PUSH_AVANT_RAPPEL = 20


def dernier_menage() -> datetime.datetime | None:
    """L'heure notée par `lintorn menage`. None : jamais notée, ou illisible."""
    note = lire_etat().get(CLE_ETAT)
    if not isinstance(note, str):
        return None
    try:
        return datetime.datetime.fromisoformat(note)
    except ValueError:
        return None


def controle_menage_memoire() -> Resultat:
    """Consultatif, ne bloque jamais : un ménage en retard n'a rien cassé."""
    if config.MEMOIRE_IA is None and not config.DOCS_IA:
        return Resultat(TITRE, "INDISPONIBLE",
                        "aucune memoire IA pour ce projet - rien a entretenir", bloquant=False)
    if config.SOUS_GIT is None:
        return Resultat(TITRE, "INDISPONIBLE",
                        "git introuvable sur cette machine - les push se comptent dans git",
                        bloquant=False)
    if not config.SOUS_GIT:
        return Resultat(TITRE, "INDISPONIBLE",
                        "pas de depot git - les push se comptent dans git", bloquant=False)
    # Sans dépôt distant, aucun push n'est jamais noté : le compte resterait à
    # zéro et le rappel ne viendrait jamais. Le dire, plutôt qu'un vert à vie.
    try:
        distants = config.git("remote")
    except (OSError, subprocess.SubprocessError):
        distants = None
    if distants is None or distants.returncode != 0:
        return Resultat(TITRE, "INDISPONIBLE", "git n'a pas repondu - aucun push compte",
                        bloquant=False)
    if not distants.stdout.strip():
        return Resultat(TITRE, "INDISPONIBLE",
                        "aucun depot distant - aucun push a compter, rien ne rappellera le menage",
                        bloquant=False)

    moment = dernier_menage()
    depuis = moment.timestamp() if moment else None
    # Un `git push` de deux branches note deux lignes à la même seconde : un seul push.
    push = len({heure for heure, _, _ in hook_git._push_notes()
                if depuis is None or heure > depuis})

    if moment is None:
        quand = f"aucun menage note, {push} push notes par git"
    else:
        quand = f"dernier menage le {moment:%d/%m/%Y}, {push} push depuis"

    if push < PUSH_AVANT_RAPPEL:
        return Resultat(TITRE, "OK", f"{quand} (rappel a {PUSH_AVANT_RAPPEL})", bloquant=False)

    origine = ("aucun ménage n'a jamais été noté" if moment is None
               else f"dernier ménage noté le {moment:%d/%m/%Y}")
    detail = "\n".join([
        f"La mémoire de ton assistant n'a pas fait de ménage depuis **{push} push** ({origine}).",
        "",
        "**Lintorn ne sait pas faire ce ménage** : il faut comprendre ce que dit la",
        "mémoire, pas seulement la lire. C'est le travail de ton assistant. Demande-lui",
        "par exemple :",
        "",
        "> Relis toute ta mémoire de ce projet et tes fichiers d'instructions. Corrige ce",
        "> qui est faux, fusionne les doublons, retire ce qui ne sert plus, raccourcis",
        "> l'index. Puis lance `lintorn menage`.",
        "",
        "Avec Claude Code, `/doctor` propose aussi d'alléger son fichier d'instructions,",
        "et `/doctor prompt-audit` y cherche les consignes périmées.",
        "",
        "`lintorn menage` note la date, et le compte repart de zéro. Lintorn te croit",
        "sur parole : il ne vérifie pas que le ménage a été fait.",
    ])
    return Resultat(TITRE, "VERIF",
                    f"{quand} - a faire faire par ton IA, puis `lintorn menage`",
                    detail, bloquant=False, detail_markdown=True)
