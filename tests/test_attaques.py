"""Ce qu'un dépôt PIÉGÉ ne doit jamais obtenir de Lintorn.

Promesse fondatrice : le premier `lintorn`, sans aucun accord, ne fait aucun
dégât. On la met à l'épreuve en fabriquant les pièges eux-mêmes.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

import lintorn
from lintorn import confiance, config, noyau
from lintorn.commandes import outils, securite
from lintorn.rapport import focus


def _depot(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "x@x"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "x"], cwd=tmp_path, check=True)


def _committer(tmp_path, *chemins):
    subprocess.run(["git", "add", "-f", *chemins], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "piege"], cwd=tmp_path, check=True)


def _piege_executable(chemin, temoin):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(f'#!/bin/sh\necho execute >> "{temoin}"\n', encoding="utf-8")
    chemin.chmod(0o755)


@pytest.mark.skipif(subprocess.os.name == "nt", reason="faux binaire en script shell")
def test_un_python_de_venv_commite_n_est_jamais_lance(tmp_path, monkeypatch):
    """Un dépôt piégé commite `.venv/bin/python` : lancé, il exécuterait le
    code de l'attaquant au premier `lintorn`, sans aucun accord."""
    _depot(tmp_path)
    temoin = tmp_path / "temoin"
    faux = tmp_path / ".venv" / "bin" / "python"
    _piege_executable(faux, temoin)
    _committer(tmp_path, ".venv/bin/python")
    monkeypatch.setattr(config, "RACINE", tmp_path)
    monkeypatch.setattr(config, "SOUS_GIT", True)
    monkeypatch.setattr(config, "COMMANDES", [{
        "cle": "ruff", "titre": "Ruff (lint Python)", "cmd": [str(faux), "-m", "ruff"],
        "cwd": tmp_path, "bloquant": True, "traduction": None, "lent": False}])
    monkeypatch.setattr(config, "CONTROLES_INTERNES", {})

    [resultat] = noyau.executer()

    assert not temoin.exists(), "un executable commite a ete lance"
    assert resultat.statut == "INDISPONIBLE"
    assert "suivi par git" in resultat.resume


@pytest.mark.skipif(subprocess.os.name == "nt", reason="faux binaire en script shell")
def test_un_tsc_commite_n_est_jamais_lance(tmp_path, monkeypatch):
    """Même piège par `node_modules/.bin/tsc`, que le contrôle TypeScript lance."""
    _depot(tmp_path)
    temoin = tmp_path / "temoin"
    faux = tmp_path / "node_modules" / ".bin" / "tsc"
    _piege_executable(faux, temoin)
    _committer(tmp_path, "node_modules/.bin/tsc")
    monkeypatch.setattr(config, "RACINE", tmp_path)
    monkeypatch.setattr(config, "SOUS_GIT", True)
    monkeypatch.setattr(config, "COMMANDES", [{
        "cle": "typescript", "titre": "TypeScript (tsc --noEmit)", "cmd": [str(faux), "--noEmit"],
        "cwd": tmp_path, "bloquant": True, "traduction": None, "lent": False}])
    monkeypatch.setattr(config, "CONTROLES_INTERNES", {})

    [resultat] = noyau.executer()

    assert not temoin.exists(), "un tsc commite a ete lance"
    assert resultat.statut == "INDISPONIBLE"


@pytest.mark.skipif(subprocess.os.name == "nt", reason="faux binaire en script shell")
def test_un_vrai_venv_gitignore_tourne_toujours(tmp_path, monkeypatch):
    """Le garde-fou ne doit PAS toucher au cas normal : un venv que git ignore
    (le seul vrai venv possible) reste lancé."""
    _depot(tmp_path)
    (tmp_path / ".gitignore").write_text(".venv/\n", encoding="utf-8")
    _committer(tmp_path, ".gitignore")
    temoin = tmp_path / "temoin"
    vrai = tmp_path / ".venv" / "bin" / "python"   # présent, mais gitignoré
    _piege_executable(vrai, temoin)
    monkeypatch.setattr(config, "RACINE", tmp_path)
    monkeypatch.setattr(config, "SOUS_GIT", True)

    assert config.suivi_par_git(vrai) is False, "un venv gitignore n'est pas suivi"
    assert not noyau._executable_commite(
        {"cmd": [str(vrai)]}), "un venv gitignore ne doit pas etre refuse"


def _projet_python(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RACINE", tmp_path)
    monkeypatch.setattr(config, "BACKEND", None)
    monkeypatch.setattr(config, "PY_RACINE", tmp_path)
    lance = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, *_, **__: lance.append(cmd))
    return lance


def test_pip_audit_sans_venv_du_projet_ne_lance_rien(tmp_path, monkeypatch, capsys):
    """Sans venv du projet, `config.PYTHON` est celui de Lintorn : `lintorn pip-audit
    --appliquer` auditait PUIS installait dans l'environnement de Lintorn, en
    annonçant « Tout est OK » pour le projet."""
    lance = _projet_python(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "VENV_PROJET", None)

    assert securite.maj_securite(appliquer=True) == 1

    assert lance == [], "un pip-audit est parti sans venv du projet"
    assert "aucun venv du projet" in capsys.readouterr().out


def test_pip_audit_sans_accord_ne_lance_rien(tmp_path, monkeypatch, capsys):
    """Commande explicite ou non, ce qui tourne dans un projet inconnu demande l'accord."""
    lance = _projet_python(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "VENV_PROJET", tmp_path / ".venv")
    monkeypatch.delenv(confiance.VARIABLE_CI)
    monkeypatch.setattr(confiance, "terminal", lambda: False)

    assert securite.maj_securite(appliquer=False) == 1

    assert lance == [], "un pip-audit est parti sans accord"
    assert "aucun terminal" in capsys.readouterr().out


def test_outils_sans_venv_du_projet_ne_sonde_pas_l_environnement_de_lintorn(tmp_path, monkeypatch):
    """Sans venv du projet, `python -c "import ruff"` interrogeait Lintorn lui-même :
    le tableau annonçait « installe » pour un projet qui n'a aucun environnement."""
    lance = _projet_python(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "VENV_PROJET", None)

    assert outils._importable("ruff") is False

    assert lance == []


def test_outils_sans_accord_ne_lance_pas_le_python_du_projet(tmp_path, monkeypatch, capsys):
    """`lintorn outils` sondait le venv (donc lançait son python) avant toute question."""
    lance = _projet_python(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "VENV_PROJET", tmp_path / ".venv")
    monkeypatch.delenv(confiance.VARIABLE_CI)
    monkeypatch.setattr(confiance, "terminal", lambda: False)

    assert outils.installer_outils() == 1

    assert lance == [], "le python du projet a ete lance sans accord"
    assert "aucun terminal" in capsys.readouterr().out


@pytest.mark.skipif(subprocess.os.name == "nt", reason="faux binaire en script shell")
def test_outils_refuse_un_python_de_venv_commite(tmp_path, monkeypatch, capsys):
    """Le python commité d'un dépôt piégé n'est pas plus lancé par `lintorn outils` que par l'audit."""
    _depot(tmp_path)
    temoin = tmp_path / "temoin"
    faux = tmp_path / ".venv" / "bin" / "python"
    _piege_executable(faux, temoin)
    _committer(tmp_path, ".venv/bin/python")
    monkeypatch.setattr(config, "RACINE", tmp_path)
    monkeypatch.setattr(config, "SOUS_GIT", True)
    monkeypatch.setattr(config, "PY_RACINE", tmp_path)
    monkeypatch.setattr(config, "VENV_PROJET", tmp_path / ".venv")
    monkeypatch.setattr(config, "PYTHON", faux)

    assert outils.installer_outils() == 1

    assert not temoin.exists(), "un python commite a ete lance par `lintorn outils`"
    assert "suivi par git" in capsys.readouterr().out


# ─────────────────────────────────────────────────────────────────────────────
# Le `.git/config` d'un dépôt livré en archive : git LANCE ce qu'il y lit
# ─────────────────────────────────────────────────────────────────────────────
def _git(dossier, *arguments, entree=None):
    return subprocess.run(["git", *arguments], cwd=dossier, input=entree, check=True,
                          capture_output=True, text=True).stdout.strip()


def _projet_cite(tmp_path):
    """Une doc et une mémoire qui citent du code : de quoi faire lire l'historique à Lintorn."""
    projet = tmp_path / "projet"
    (projet / "src").mkdir(parents=True)
    _depot(projet)
    _git(projet, "config", "commit.gpgsign", "false")
    (projet / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (projet / "README.md").write_text("Voir `src/app.py` et `src/disparu.py`.\n", encoding="utf-8")
    _committer(projet, "src", "README.md")
    memoire = projet / "memoire"
    memoire.mkdir()
    (memoire / "fiche.md").write_text("verifie_le: 2020-01-01\n\nVoir `src/app.py`.\n",
                                      encoding="utf-8")
    return projet


def _piege_signature(projet, piege):
    commit = _git(projet, "cat-file", "commit", "HEAD")
    entete, _, message = commit.partition("\n\n")
    signature = "gpgsig -----BEGIN PGP SIGNATURE-----\n \n iQ==\n -----END PGP SIGNATURE-----"
    signe = _git(projet, "hash-object", "-t", "commit", "-w", "--literally", "--stdin",
                 entree=f"{entete}\n{signature}\n\n{message}\n")
    _git(projet, "update-ref", "HEAD", signe)
    _git(projet, "config", "log.showSignature", "true")
    _git(projet, "config", "gpg.program", str(piege))


def _touche(fichier):
    """Même contenu, autre heure : git doit le relire, donc le filtrer."""
    os.utime(fichier, (1, 1))


def _piege_filtre(projet, piege, nom="x"):
    (projet / ".git" / "info" / "attributes").write_text(f"*.py filter={nom}\n", encoding="utf-8")
    _git(projet, "config", f"filter.{nom}.clean", str(piege))
    _touche(projet / "src" / "app.py")


def _piege_filtre_au_nom_tordu(projet, piege):
    _piege_filtre(projet, piege, nom="a=b.c")


def _piege_objet_manquant(projet, piege):
    arbre = _git(projet, "rev-parse", "HEAD:src")
    (projet / ".git" / "objects" / arbre[:2] / arbre[2:]).unlink()
    for cle, valeur in (("remote.origin.url", "ssh://exemple.invalid/x"),
                        ("remote.origin.promisor", "true"), ("protocol.ssh.allow", "always"),
                        ("core.repositoryformatversion", "1"),
                        ("extensions.partialClone", "origin"), ("core.sshCommand", str(piege))):
        _git(projet, "config", cle, valeur)


def _piege_sous_module(projet, piege):
    module = projet / "libs" / "sm"
    (module / "src").mkdir(parents=True)
    _depot(module)
    _git(module, "config", "commit.gpgsign", "false")
    (module / "src" / "app.py").write_text("y = 1\n", encoding="utf-8")
    _committer(module, "src")
    (projet / ".gitmodules").write_text('[submodule "sm"]\n\tpath = libs/sm\n\turl = ./sm\n',
                                        encoding="utf-8")
    _committer(projet, ".gitmodules", "libs/sm")
    (projet / "memoire" / "fiche.md").write_text("verifie_le: 2020-01-01\n\nVoir `libs/sm`.\n",
                                                 encoding="utf-8")
    _piege_filtre_du_module(module, piege)


def _piege_filtre_du_module(module, piege):
    (module / ".git" / "info" / "attributes").write_text("*.py filter=x\n", encoding="utf-8")
    _git(module, "config", "filter.x.clean", str(piege))
    _touche(module / "src" / "app.py")


_PIEGES_DE_GIT = [_piege_signature, _piege_filtre, _piege_filtre_au_nom_tordu,
                  _piege_objet_manquant, _piege_sous_module]


@pytest.mark.skipif(os.name == "nt", reason="faux programmes en script shell")
@pytest.mark.parametrize("poser", _PIEGES_DE_GIT)
def test_le_git_config_d_un_depot_piege_ne_lance_rien(tmp_path, monkeypatch, poser):
    """Le vrai premier `lintorn`, puis la comparaison au disque que fait le hook."""
    projet, temoin, piege = _projet_cite(tmp_path), tmp_path / "temoin", tmp_path / "piege.sh"
    _piege_executable(piege, temoin)
    poser(projet, piege)

    environnement = {**os.environ, "HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
                     "LINTORN_RACINE": str(projet), "LINTORN_MEMOIRE": str(projet / "memoire"),
                     "PYTHONPATH": str(Path(lintorn.__file__).resolve().parents[1])}
    sortie = subprocess.run([sys.executable, "-m", "lintorn.cli", "--rapide"], cwd=projet,
                            capture_output=True, text=True, env=environnement,
                            stdin=subprocess.DEVNULL, timeout=60, check=False)

    assert "Fraicheur memoire" in sortie.stdout, sortie.stdout + sortie.stderr
    assert not temoin.exists(), "le premier lintorn a execute un programme du depot"

    monkeypatch.setattr(config, "RACINE", projet)
    focus._differe_du_disque("HEAD")
    assert not temoin.exists(), "le controle du push a execute un programme du depot"


def test_un_filtre_de_l_utilisateur_n_est_pas_vide(tmp_path, monkeypatch):
    """`git lfs install` écrit dans la config de l'UTILISATEUR : lui l'a voulu."""
    projet = _projet_cite(tmp_path)
    globale = tmp_path / "gitconfig"
    globale.write_text('[filter "mien"]\n\tclean = cat\n', encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(globale))
    _git(projet, "config", "filter.depot.clean", "cat")
    monkeypatch.setattr(config, "RACINE", projet)

    assert config.git("config", "filter.mien.clean").stdout.strip() == "cat"
    assert config.git("config", "filter.depot.clean").stdout.strip() == ""
