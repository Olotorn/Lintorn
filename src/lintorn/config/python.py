# Lintorn
"""Le python qui audite : celui du venv DU PROJET, jamais celui de Lintorn."""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

from .. import config


# ⚠️ Placé APRÈS `PROJET` exprès : le projet a le dernier mot sur son venv,
#    il faut donc avoir lu sa config avant de chercher.
def _dans_le_projet(chemin: Path) -> bool:
    """Le chemin est-il sous la racine auditée ? (hors projet → False)"""
    try:
        chemin.resolve().relative_to(config.RACINE)
    except (ValueError, OSError):
        return False
    return True


def _interpreteur(dossier: Path) -> Path | None:
    """Le python d'un dossier de venv, façon Unix ou façon Windows. None sinon."""
    for relatif in ("bin/python", "bin/python3", "Scripts/python.exe"):
        candidat = dossier / relatif
        if candidat.exists():
            return candidat
    return None


class VenvCasse(NamedTuple):
    """Un venv qui est là, mais dont le Python a changé ou disparu sous lui."""
    dossier: Path
    cree_pour: str | None   # « 3.14 », ce que dit son pyvenv.cfg
    lance: str | None       # « 3.15 », ce qu'il lance maintenant ; None : son Python est introuvable
    vise: str               # le nom du Python qu'il vise


# La cible réelle d'un `bin/python` porte sa version : `python3.15`, `pypy3.10`.
_RX_VERSION_DU_NOM = re.compile(r"^(?:python|pypy)(\d+\.\d+)", re.IGNORECASE)


def _pyvenv_cfg(dossier: Path) -> dict[str, str] | None:
    """Ce que le venv dit de lui-même. None : ce dossier n'est pas un venv."""
    try:
        texte = (dossier / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    paires = (ligne.partition("=") for ligne in texte.splitlines())
    return {cle.strip().lower(): valeur.strip() for cle, _, valeur in paires}


def _a_des_paquets(dossier: Path, version: str) -> bool:
    """Des paquets sont-ils installés dans ce venv pour CETTE version de Python ?"""
    return any(True for suffixe in ("", "t")    # « t » : un Python sans GIL
               for _ in dossier.glob(f"lib/py*{version}{suffixe}/site-packages/*.dist-info"))


def _base_disparue(cfg: dict[str, str]) -> bool:
    """Sous Windows, le `python.exe` du venv relance celui de `home` : est-il encore là ?

    Seule une absence CERTAINE compte : le Python du Microsoft Store vit dans un
    dossier que Windows refuse souvent de lire, et ce refus n'est pas une panne.
    """
    if sys.platform != "win32" or not cfg.get("home"):
        return False
    try:
        os.lstat(Path(cfg["home"]) / "python.exe")
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False
    return False


def _venv_casse(dossier: Path) -> config.VenvCasse | None:
    """Ce venv est-il CASSÉ ? Lu dans ses fichiers : rien n'est lancé, donc rien à accorder.

    ⚠️ Une mise à jour du système suffit. Le `bin/python` d'un venv est souvent un
    lien vers `/usr/bin/python3` : le jour où celui-ci passe de 3.14 à 3.15, le
    venv lance 3.15, qui cherche ses paquets dans `lib/python3.15/`, vide. Tout
    est resté dans `lib/python3.14/`. Lintorn affichait le venv au vert, et
    chaque outil « pas installé ». L'autre forme : le lien vise un Python
    supprimé, et le venv passait pour ABSENT.

    Il faut les TROIS preuves pour la première : les versions diffèrent, les
    paquets sont sous l'ancienne, aucun sous la nouvelle. Un venv remis en état
    par `pip` sans être recréé marche, même si son pyvenv.cfg date. Une version
    qu'on ne sait pas lire ne prouve rien. Et seul X.Y compte : de 3.14.8 à
    3.14.10, un venv marche toujours.
    """
    cfg = config._pyvenv_cfg(dossier)
    if cfg is None:
        return None
    # venv écrit `version`, virtualenv et uv `version_info`.
    lu = re.match(r"\d+\.\d+", cfg.get("version_info") or cfg.get("version", ""))
    cree_pour = lu.group() if lu else None

    interpreteur = config._interpreteur(dossier)
    if interpreteur is None or config._base_disparue(cfg):
        lien = dossier / "bin" / "python"
        try:
            vise = lien.resolve().name if lien.is_symlink() else f"Python {cree_pour or ''}".strip()
        except (OSError, RuntimeError):     # un lien qui tourne en rond
            vise = lien.name
        return config.VenvCasse(dossier, cree_pour, None, vise)

    try:
        reel = interpreteur.resolve().name
    except (OSError, RuntimeError):
        return None
    lu = config._RX_VERSION_DU_NOM.match(reel)
    lance = lu.group(1) if lu else None
    if lance is None or cree_pour is None or lance == cree_pour:
        return None
    if config._a_des_paquets(dossier, lance) or not config._a_des_paquets(dossier, cree_pour):
        return None
    return config.VenvCasse(dossier, cree_pour, lance, reel)


def _emplacements_du_venv() -> Iterator[Path]:
    """Les emplacements conventionnels, dans l'ordre où on les essaie.

    `PY_RACINE` couvre le projet Python rangé dans un sous-dossier sans être Django.
    """
    for base in filter(None, (config.BACKEND, config.PY_RACINE, config.RACINE)):
        for nom in ("venv", ".venv", "env"):
            yield base / nom


def _venv_casse_du_projet() -> config.VenvCasse | None:
    """Le premier venv cassé, là où `_python_du_projet` cherche. None : aucun.

    Rendu même quand un AUTRE venv est sain : on se sert du sain, mais on dit
    lequel on a laissé de côté.
    """
    declare = config._venv_declare()
    if declare is not None:
        return config._venv_casse(declare)
    actif = os.environ.get("VIRTUAL_ENV", "").strip()
    possibles = [Path(actif)] if actif and config._dans_le_projet(Path(actif)) else []
    return next(filter(None, map(config._venv_casse, [*possibles, *config._emplacements_du_venv()])), None)


def _venv_declare() -> Path | None:
    """Le venv que le PROJET déclare. Son avis prime sur toute convention.

    Indispensable : poetry, pdm et conda rangent leur venv HORS du projet,
    dans un cache dont aucune convention de nom ne permet de deviner le
    chemin. Sans cette porte de sortie, ces projets seraient condamnés à
    l'alerte sans aucun moyen de la lever — donc à apprendre à l'ignorer.

        [tool.lintorn]
        venv = "../.venvs/api"
    """
    declare = str(config.PROJET.get("venv", "")).strip()
    if not declare:
        return None
    chemin = Path(declare).expanduser()
    # `resolve()` aplatit les `../` : le message d'erreur doit pouvoir se
    # relire, et un chemin non normalisé se compare mal.
    return (chemin if chemin.is_absolute() else config.RACINE / chemin).resolve()


def _python_du_projet() -> tuple[str, Path | None, str | None]:
    """Le python du projet audité, avec ses dépendances — pas celui de Lintorn.

    Un `ruff` ou un `pytest` lancé avec le python de Lintorn ne verrait aucune
    des dépendances du projet. Et depuis que Lintorn s'installe par `pip`, ce
    python-là peut être celui de la MACHINE : `pip-audit` inspecterait alors
    les paquets du système au lieu de ceux du projet, et répondrait avec
    aplomb sur un environnement que personne n'a demandé à auditer.

    ⚠️ REND TROIS CHOSES, et c'est le cœur du correctif. L'ancienne version ne
    rendait que l'interpréteur : le repli sur `sys.executable` était donc
    indiscernable d'une vraie trouvaille, et aucun contrôle ne pouvait le
    signaler. Un contrôle qui devient muet est plus dangereux qu'un rouge.

        (python, venv retenu ou None si repli, souci de déclaration ou None)

    Un venv cassé n'est jamais retenu : `config.VENV_CASSE` dit lequel, et pourquoi.
    """
    declare = config._venv_declare()
    if declare is not None:
        if config._venv_casse(declare):
            return sys.executable, None, None       # surtout pas « introuvable » : il est là
        interpreteur = config._interpreteur(declare)
        if interpreteur is not None and config.suivi_par_git(interpreteur):
            # Déclaré ET commité : une charge utile, pas un venv. Voir
            # `config.suivi_par_git`. On ne le lance pas, et on le dit.
            return sys.executable, None, (
                f"venv declare suivi par git : {str(config.PROJET.get('venv', '')).strip()}"
                " - un venv ne se commite pas, les outils Python ne tournent pas")
        if interpreteur is not None:
            return str(interpreteur), declare, None
        # Déclaré mais absent : surtout pas un repli muet. Le projet a dit où
        # regarder ; « je n'ai pas trouvé » lui revient de droit.
        brut = str(config.PROJET.get("venv", "")).strip()
        return sys.executable, None, f"venv declare introuvable : {brut}"

    # `VIRTUAL_ENV` seulement s'il pointe DANS le projet. Un `source
    # .venv/bin/activate` fait sur le venv de LINTORN le renseigne tout autant,
    # et on auditerait alors le projet avec l'environnement de l'outil.
    actif = os.environ.get("VIRTUAL_ENV", "").strip()
    if actif:
        dossier = Path(actif)
        interpreteur = config._interpreteur(dossier)
        if (interpreteur is not None and config._dans_le_projet(dossier)
                and not config.suivi_par_git(interpreteur) and not config._venv_casse(dossier)):
            return str(interpreteur), dossier, None

    commite = None
    for dossier in config._emplacements_du_venv():
        interpreteur = config._interpreteur(dossier)
        if interpreteur is None:
            continue
        if config.suivi_par_git(interpreteur):
            commite = interpreteur   # charge utile commitée, pas un venv
            continue
        if config._venv_casse(dossier):
            continue
        return str(interpreteur), dossier, None

    if commite is not None:
        return sys.executable, None, (
            f"interpreteur suivi par git ignore : {commite.relative_to(config.RACINE).as_posix()}"
            " - un venv ne se commite pas, les outils Python ne tournent pas")
    return sys.executable, None, None
