# Lintorn
"""Le tri par bloc : en mode rapide, ne pas relancer des tests dont rien n'a changé.

Un BLOC est le dossier où l'outil tourne (`cwd`) : `api/` pour pytest, `front/`
pour vitest. Sa dernière suite au vert est notée dans `etat.json` avec une
empreinte de tout ce qu'elle a pu lire ; tant que l'empreinte est la même, le
mode rapide redit ce vert au lieu de le refaire.

  ▸ Éteint par défaut : `tests_par_bloc = true` dans `[controles]` pour pytest,
    `par_bloc = true` dans une `[[commandes]]`. `lintorn bloc` les pose.
  ▸ Jamais pendant un push, ni dans l'audit complet : eux relancent tout. C'est
    ce qui rattrape un test qui lit HORS de son bloc, que l'empreinte ignore.
  ▸ Au moindre doute (fichier illisible, sous-module, liste coupée), on relance :
    se tromper dans ce sens coûte du temps, dans l'autre un faux vert.

⚠️ PAS UN TRI TEST PAR TEST. Déduire des imports, ou de la couverture, quels
   tests un changement concerne rate les réglages, les gabarits, les données
   lues par un test : « aucun test à lancer » alors que deux cassaient.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
from pathlib import Path

from . import __version__, chemins, config
from .base import Resultat, ecrire_etat, lire_etat

# Le début de la ligne d'un outil non relancé : le verdict le reconnaît, pour
# le nommer à part au lieu de le compter parmi les outils muets.
NON_RELANCE = "NON RELANCE (mode --rapide)"

# {clé de la commande: {"quand", "empreinte", "resume"}}
CLE_ETAT = "verts_par_bloc"

# Ce que chaque gestionnaire de paquets JavaScript réécrit à l'installation :
# `node_modules` est ignoré par git, une mise à jour n'y laisserait pas de trace.
_TEMOINS_NODE = (".package-lock.json", ".modules.yaml", ".yarn-integrity", ".yarn-state.yml")


def _au_dessus(bloc: Path) -> list[Path]:
    """Les dossiers entre le bloc et la racine du projet, racine comprise."""
    return [dossier for dossier in bloc.parents if dossier.is_relative_to(config.RACINE)]


def _fichiers_env(bloc: Path) -> list[Path]:
    """Les `.env` : ignorés par git, et pourtant ils changent ce que font les tests."""
    trouves = [fichier for dossier in _au_dessus(bloc) for fichier in dossier.glob(".env*")]
    for dossier, sous_dossiers, noms in os.walk(bloc):
        sous_dossiers[:] = [nom for nom in sous_dossiers if nom not in config.IGNORES
                            and Path(dossier) / nom != config.VENV_PROJET]
        trouves += [Path(dossier) / nom for nom in noms if nom.startswith(".env")]
    return [fichier for fichier in trouves if fichier.is_file()]


def _fichiers(bloc: Path) -> list[Path]:
    """Ce que la suite a pu lire : tout le bloc, et les réglages posés au-dessus.

    Au-dessus, les fichiers directs seulement (pyproject.toml, package.json d'un
    workspace), sans la doc : un README retouché n'a jamais cassé un test.
    """
    tous = config._fichiers_du_projet()
    # Hors dépôt, la liste s'arrête à cette limite : ce qui est au-delà
    # changerait sans qu'on le voie.
    if len(tous) >= config.LIMITE_HORS_GIT:
        raise OSError("trop de fichiers pour tous les lire")
    dedans = [fichier for fichier in tous if fichier.is_relative_to(bloc)]
    if not dedans:
        raise OSError("aucun fichier du projet dans ce dossier")
    dessus = set(_au_dessus(bloc))
    doc = {Path(motif).suffix for motif in config.FORMATS_DOC}
    reglages = [fichier for fichier in tous if fichier.parent in dessus
                and fichier.suffix.lower() not in doc]
    # Ce que Lintorn écrit change à chaque lancement : compté, rien ne serait
    # jamais « inchangé » dans un projet dont le bloc est la racine.
    siens = config.sorties_de_lintorn()
    cache = config.DOSSIER_LINTORN / "cache"
    return sorted({fichier for fichier in [*dedans, *reglages, *_fichiers_env(bloc)]
                   if fichier not in siens and not fichier.is_relative_to(cache)})


def _contenu(fichier: Path) -> str:
    """L'empreinte d'UN fichier. Lève OSError si on ne peut pas répondre de lui."""
    # `config.git` remplace ce qu'il ne sait pas décoder : ce nom-là ne désigne
    # plus le vrai fichier, qui changerait en passant pour « absent ».
    if "\ufffd" in fichier.name or "\ufffd" in str(fichier.parent):
        raise OSError("nom de fichier illisible")
    lien = os.readlink(fichier) if fichier.is_symlink() else ""
    if not fichier.exists():
        return f"absent {lien}"         # supprimé, mais encore suivi par git
    if not fichier.is_file():
        raise OSError(f"{fichier.name} n'est pas un fichier")   # sous-module, tube, lien de dossier
    with fichier.open("rb") as flux:
        return f"{hashlib.file_digest(flux, 'sha256').hexdigest()} {lien}"


def _date_de(fichier: Path) -> list:
    etat = fichier.stat()
    return [str(fichier), etat.st_size, etat.st_mtime_ns]


def _environnement(entree: dict, bloc: Path) -> list:
    """Ce qui fait tourner la suite sans être dans le projet : l'interpréteur, les paquets.

    ⚠️ Un Python du système remplacé sous un venv (3.14 devenu 3.15) laisse le
    projet identique et casse tous les tests. Sans cette part de l'empreinte,
    Lintorn redirait le vert d'avant la mise à jour.
    """
    programme = str(entree["cmd"][0])
    noms = [programme, *(["node"] if (bloc / "package.json").is_file() else [])]
    trouves = []
    for nom in noms:
        chemin = bloc / nom if "/" in nom or "\\" in nom else Path(shutil.which(nom) or "")
        if not chemin.is_file():
            raise OSError(f"{nom} introuvable")
        trouves.append(_date_de(chemin.resolve()))

    paquets: list[Path] = []
    if config.VENV_PROJET is not None and programme == str(config.PYTHON):
        for motif in ("lib/python*/site-packages/*.dist-info", "Lib/site-packages/*.dist-info"):
            paquets += config.VENV_PROJET.glob(motif)
    for dossier in [bloc, *_au_dessus(bloc)]:
        paquets += [dossier / "node_modules" / nom for nom in _TEMOINS_NODE
                    if (dossier / "node_modules" / nom).is_file()]
    return trouves + [_date_de(paquet) for paquet in sorted(paquets)]


def empreinte(entree: dict) -> str | None:
    """Une somme de tout ce que cette commande peut lire. None : on ne sait pas, donc on relance."""
    bloc = Path(str(entree["cwd"]))
    try:
        matiere = [__version__, [str(morceau) for morceau in entree["cmd"]],
                   _environnement(entree, bloc),
                   [[str(fichier), _contenu(fichier)] for fichier in _fichiers(bloc)]]
    except (OSError, ValueError):
        return None
    return hashlib.sha256(json.dumps(matiere).encode("utf-8")).hexdigest()


def _notes() -> dict:
    notes = lire_etat().get(CLE_ETAT)
    return dict(notes) if isinstance(notes, dict) else {}


def nom_du(entree: dict) -> str:
    bloc = Path(str(entree["cwd"]))
    return "ce projet" if bloc == config.RACINE else chemins.relatif(bloc)


def triables() -> list[dict]:
    """Ce que le tri peut concerner ici : pytest, et les commandes du projet que le mode rapide lance."""
    return [entree for entree in config.COMMANDES
            if (entree.get("du_projet") or entree["cle"] == "tests") and not entree["lent"]]


def tout_oublier() -> None:
    if _notes():
        ecrire_etat(CLE_ETAT, {})


def deja_vert(entree: dict, actuelle: str | None) -> Resultat | None:
    """La ligne à afficher à la place du lancement, ou None s'il faut lancer.

    Un vert vaut pour la JOURNÉE : des tests dépendent de la date (une échéance,
    un changement d'année), et rien dans les fichiers ne le dirait.
    """
    note = _notes().get(entree["cle"])
    if actuelle is None or not isinstance(note, dict) or note.get("empreinte") != actuelle:
        return None
    try:
        quand = datetime.datetime.fromisoformat(str(note.get("quand")))
    except ValueError:
        return None
    maintenant = datetime.datetime.now()
    if quand.date() != maintenant.date() or quand > maintenant:
        return None
    ou = nom_du(entree)
    return Resultat(
        entree["titre"], "INDISPONIBLE",
        f"{NON_RELANCE} - rien n'a change dans {ou} depuis le vert de {quand:%H:%M} : "
        f"{note.get('resume')}",
        f"Lintorn n'a **pas relancé** cet outil. Sa dernière suite entière était au vert à "
        f"{quand:%H:%M}, et depuis, rien n'a bougé dans ce qu'il lit : les fichiers de {ou}, "
        "les réglages posés au-dessus, les `.env`, les paquets installés.\n\n"
        "Ce que ce tri ne voit pas : un test qui lit un fichier **hors** de ce dossier. "
        "Le `git push` relance toujours tout, et pour le faire maintenant :\n\n"
        "```bash\nlintorn\n```",
        bloquant=False, detail_markdown=True)


def oublier(entree: dict) -> None:
    """Retire le vert noté, AVANT de relancer.

    Après, il serait trop tard : une suite partie en boucle puis arrêtée au
    clavier laisserait l'ancien vert, et le lancement suivant le redirait.
    """
    notes = _notes()
    if notes.pop(entree["cle"], None) is not None:
        ecrire_etat(CLE_ETAT, notes)


def noter(entree: dict, avant: str | None, resultat: Resultat) -> str | None:
    """Note ce vert, si c'en est un. Rend pourquoi il n'a pas pu l'être, sinon None.

    L'empreinte est reprise APRÈS la suite : un fichier enregistré pendant
    qu'elle tournait n'a peut-être pas été testé.
    """
    if resultat.statut != "OK":
        return None
    if avant is None:
        return f"sera relance : {nom_du(entree)} n'a pas pu etre lu en entier"
    if empreinte(entree) != avant:
        return f"sera relance : {nom_du(entree)} a change pendant la suite"
    ecrire_etat(CLE_ETAT, {**_notes(), entree["cle"]: {
        "quand": datetime.datetime.now().isoformat(timespec="seconds"),
        "empreinte": avant, "resume": resultat.resume}})
    return None
