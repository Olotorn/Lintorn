# Lintorn
"""Quel python audite : celui du venv du projet, ou aucun ?"""

from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

from ... import chemins, config
from ...base import Resultat


def controle_python_projet() -> Resultat:
    """Les outils tournent-ils sur le venv DU PROJET, ou sur celui de la machine ?

    LA PANNE : faute de venv aux emplacements connus, `_python_du_projet()`
    retombait sur `sys.executable` — et ne le disait à personne. Tant que
    Lintorn vivait dans le venv du projet, le repli était sans conséquence.
    Depuis qu'il s'installe par `pip` sur la machine, il désigne le python
    DU SYSTÈME.

    Ce que ça change, et pourquoi ce n'est pas un détail cosmétique :

      * `Dependances vs venv` compare `requirements.txt` aux paquets du
        SYSTÈME. Il répond, avec aplomb, sur un environnement que personne
        n'a demandé à auditer.
      * `pip-audit` audite les failles de la MACHINE, pas celles du projet.
      * `pytest` exécute le code du projet sans aucune de ses dépendances.

    Aucun de ces trois-là ne passe au rouge pour autant : ils rendent un
    verdict plausible sur le mauvais environnement. C'est exactement la panne
    que Lintorn existe pour supprimer, et il l'avait chez lui.

    NON BLOQUANT : un projet peut légitimement n'avoir aucun venv (on
    l'installe à l'instant, la CI monte l'environnement autrement). Bloquer
    ferait de ce contrôle une gêne qu'on apprend à contourner. Il informe —
    mais il ne se tait plus.
    """
    titre = "Python du projet (venv)"

    # Le projet a DÉCLARÉ un venv et il n'est pas là. C'est le cas le plus
    # grave : quelqu'un a pris la peine de répondre à la question, et la
    # réponse est fausse. Passer outre en silence trahirait sa confiance.
    if config.VENV_SOUCI:
        return Resultat(
            titre, "ALERTE", config.VENV_SOUCI,
            "La configuration du projet declare un venv a un emplacement ou "
            "il n'existe pas. Les outils Python (ruff, vulture, pip-audit, "
            "pytest) ne sont donc pas lances : sur un autre python, ils "
            "analyseraient un autre environnement que le tien.\n\n"
            "Corrige `venv` dans `[tool.lintorn]` (ou dans "
            "`.lintorn/config.toml`), ou retire la ligne pour laisser Lintorn "
            "chercher aux emplacements habituels.",
            bloquant=False, detail_markdown=True,
        )

    # Rien a auditer n'est PAS un feu vert : un projet Go ou JavaScript n'a
    # aucun python, et lui reclamer un venv fabriquerait le faux positif
    # qu'on apprend a ignorer.
    if config.PY_RACINE is None and config.PY_SANS_TEMOIN:
        # Gris, pas rouge : rien n'est cassé, mais rien n'est vérifié non plus.
        return Resultat(
            titre, "INDISPONIBLE",
            "des fichiers .py, mais aucun temoin de projet Python - "
            "les outils Python ne tournent pas",
            "Lintorn reconnaît un projet Python à l'un de ces fichiers : "
            "`pyproject.toml`, `requirements.txt`, `setup.py`, `setup.cfg`, "
            "`Pipfile` (Pipenv) ou `environment.yml` (conda). Il n'en a trouvé "
            "aucun : ruff, pytest et pip-audit ne tournent donc pas.\n\n"
            "Si ces fichiers `.py` sont ton projet, ajoute-lui l'un de ces "
            "fichiers — le plus simple :\n\n"
            "```toml\n# pyproject.toml\n[project]\nname = \"mon-projet\"\n```\n\n"
            "Si ce ne sont que quelques scripts d'appoint dans un projet d'un "
            "autre langage, il n'y a rien à faire.",
            bloquant=False, detail_markdown=True,
        )

    if config.PY_RACINE is None:
        return Resultat(
            titre, "INDISPONIBLE",
            "aucun code Python dans ce projet - rien a verifier",
            bloquant=False,
        )

    casse = config.VENV_CASSE
    if config.VENV_PROJET is not None:
        a_cote = f" ({_nom_du(casse)} est casse, laisse de cote)" if casse else ""
        return Resultat(
            titre, "OK",
            f"venv du projet : {chemins.relatif(config.VENV_PROJET, resoudre=True)}{a_cote}",
            bloquant=False,
        )

    if casse:
        return _signaler_le_casse(titre, casse)

    # Repli : aucun venv. Les outils Python ne sont PAS lancés (voir
    # `noyau._sans_le_python_du_projet`) ; c'est ici qu'on dit pourquoi, et
    # comment en sortir.
    dossier, commande = _creer_le_venv()
    return Resultat(
        titre, "ALERTE",
        "aucun venv trouve - les outils Python ne sont pas lances",
        "Lintorn cherche un venv dans `venv/`, `.venv/` et `env/`, a la racine "
        "du projet comme dans son dossier Python. Il n'en a trouve aucun.\n\n"
        "Il ne lance donc **ni ruff, ni vulture, ni pip-audit, ni pytest** : "
        "avec son propre python, ils rendraient un verdict plausible sur un "
        "autre environnement que le tien. pip-audit, par exemple, auditerait "
        "les paquets de Lintorn et pas ceux du projet.\n\n"
        "**Deux facons de regler :**\n\n"
        "```bash\n"
        f"cd {dossier} && {commande}\n"
        "```\n\n"
        "ou, si ton venv vit ailleurs (poetry, pdm, conda, pipenv), dis-lui ou :\n\n"
        "```toml\n"
        "[tool.lintorn]\n"
        'venv = "../.venvs/mon-projet"\n'
        "```",
        bloquant=False, detail_markdown=True,
    )


def _nom_du(casse: config.VenvCasse) -> str:
    """Le venv tel que le projet l'écrit : déclaré ailleurs, son chemin absolu nommerait la machine."""
    return str(config.PROJET.get("venv", "")).strip() or chemins.relatif(casse.dossier)


def dire_le_casse(casse: config.VenvCasse) -> str:
    if casse.lance:
        return (f"venv casse : {_nom_du(casse)} a ete cree pour Python {casse.cree_pour}, "
                f"il lance Python {casse.lance} - a reconstruire")
    return (f"venv casse : {_nom_du(casse)} vise {casse.vise}, introuvable sur cette machine "
            "- a reconstruire")


def reconstruire(casse: config.VenvCasse) -> list[str]:
    """Les commandes qui remettent ce venv en état, à taper depuis la racine du projet.

    `--clear` vide le dossier avant de le recréer au même endroit : ni venv
    neuf à côté du cassé, ni `rm -rf` à taper. Lintorn ne le fait pas lui-même :
    vider l'environnement de quelqu'un est sa décision.
    """
    windows = sys.platform == "win32"
    base = casse.dossier.parent
    commandes = [] if base == config.RACINE else [f"cd {shlex.quote(chemins.relatif(base))}"]
    if (base / "uv.lock").is_file():
        return [*commandes, "uv sync", "lintorn outils"]
    nom = shlex.quote(casse.dossier.name)
    python = f"{nom}\\Scripts\\python.exe" if windows else f"{nom}/bin/python"
    commandes.append(f"{'python.exe' if windows else 'python3'} -m venv --clear {nom}")
    if config.REQUIREMENTS is not None:
        # Depuis le dossier du venv, jamais en absolu : le rapport porterait le nom de la machine.
        fichier = Path(os.path.relpath(config.REQUIREMENTS, base)).as_posix()
        commandes.append(f"{python} -m pip install -r {shlex.quote(fichier)}")
    else:
        commandes.append(f"{python} -m pip install -e .    # ou la commande qui installe ton projet")
    return [*commandes, "lintorn outils"]


def _signaler_le_casse(titre: str, casse: config.VenvCasse) -> Resultat:
    """Le venv est là, mais plus aucun outil Python ne peut y tourner.

    BLOQUANT quand son Python a changé : ces outils tournaient, ils ne tournent
    plus, et le push était déjà refusé par la pluie d'erreurs qui en découlait.
    Les taire sans rien refuser ouvrirait la porte à ce qu'ils arrêtaient. NON
    BLOQUANT quand son Python est introuvable : un venv créé dans un conteneur,
    vu depuis la machine, a toujours cet aspect, et il n'y a rien à réparer.
    """
    if casse.lance:
        raison = (f"Ce venv a été créé pour Python **{casse.cree_pour}**, et ses paquets y sont "
                  f"toujours rangés. Mais son `python` lance maintenant Python **{casse.lance}**, qui les "
                  "cherche ailleurs : pour lui, rien n'est installé. C'est presque toujours une mise "
                  "à jour du système, pas une erreur de ta part.")
    else:
        raison = (f"Ce venv vise un Python (`{casse.vise}`) qui n'existe pas sur cette machine : une "
                  "mise à jour l'a retiré, ou le venv a été créé ailleurs.\n\n"
                  "**S'il a été créé dans un conteneur**, il est fait pour y servir : ne le "
                  "reconstruis pas ici, lance plutôt Lintorn dans le conteneur.")
    commandes = "\n".join(reconstruire(casse))
    return Resultat(
        titre, "ALERTE", dire_le_casse(casse),
        f"{raison}\n\n"
        "Lintorn ne lance donc aucun outil Python (ruff, pytest, vulture, pip-audit, Django) : "
        "tous répondraient « pas installé », ce qui est faux, et réinstaller un par un ne réparerait "
        "rien.\n\n"
        "**Pour le reconstruire au même endroit** (le contenu du venv est effacé puis réinstallé, "
        "ton code n'est pas touché) :\n\n"
        f"```bash\n{commandes}\n```\n\n"
        "Si `requirements.txt` ne donne pas de numéros de version, tu auras les plus récentes, pas "
        "forcément celles d'avant : relance tes tests.",
        bloquant=casse.lance is not None, detail_markdown=True,
    )


def _creer_le_venv() -> tuple[str, str]:
    """(dossier, commande) qui crée le venv, avec l'outil que le projet utilise déjà.

    Un projet uv à qui l'on conseille `python3 -m venv` se retrouve avec un
    venv vide, sans aucune de ses dépendances : les outils y tourneraient,
    mais sur rien de ce que le projet installe vraiment.
    """
    for base in dict.fromkeys(filter(None, (config.PY_RACINE, config.RACINE))):
        if (base / "uv.lock").is_file():
            return chemins.relatif(base, resoudre=True) or ".", "uv sync"
    return chemins.relatif(config.PY_RACINE, resoudre=True) or ".", "python3 -m venv .venv"
