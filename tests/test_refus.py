"""Un contrôle coupé EXPRÈS : plus proposé, mais toujours nommé.

`deploy = false  # remplace par ma commande` : `lintorn outils` proposait encore
de le rallumer, sans montrer la note. Par le vrai programme : la config se lit à
l'import.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tomllib

import pytest

from lintorn import config
from lintorn.commandes import outils

NOTE = "remplace par la commande `deploy_prod`"


@pytest.fixture
def projet(tmp_path):
    """Un projet Python et Rust, sans venv : assez pour deux contrôles opt-in de nature différente."""
    racine = tmp_path / "projet"
    (racine / ".lintorn").mkdir(parents=True)
    (racine / "requirements.txt").write_text("django\n", encoding="utf-8")
    (racine / "manage.py").write_text("", encoding="utf-8")
    (racine / "a.py").write_text("x = 1\n", encoding="utf-8")
    return racine


def _regler(projet, controles: str, fichier=".lintorn/config.toml", table="controles"):
    (projet / fichier).write_text(f"[{table}]\n{controles}\n", encoding="utf-8")


def _lintorn(projet, *mots) -> str:
    environnement = {**os.environ, "LINTORN_RACINE": str(projet), "LINTORN_CONFIANCE": "oui"}
    environnement.pop("VIRTUAL_ENV", None)
    sortie = subprocess.run([sys.executable, "-m", "lintorn", *mots], cwd=projet, env=environnement,
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=False)
    assert "Traceback" not in sortie.stderr, sortie.stderr
    return sortie.stdout


@pytest.mark.parametrize("fichier, table", [
    (".lintorn/config.toml", "controles"), ("pyproject.toml", "tool.lintorn.controles")])
def test_un_controle_coupe_expres_n_est_plus_propose_mais_reste_nomme(projet, fichier, table):
    """`deploy` porte la note de l'utilisateur, `django_check` le texte que `lintorn init` écrit."""
    _regler(projet, f"deploy = false  # {NOTE}\nmigrations = true\n"
                    f"django_check   = false   # {config.ROLES_DES_CONTROLES['django_check']}", fichier, table)

    sortie = _lintorn(projet, "outils")
    status = _lintorn(projet, "status")
    _lintorn(projet, "rapide")
    rapport = (projet / ".lintorn" / "rapport.md").read_text(encoding="utf-8")

    assert "Activer check --deploy" not in sortie, "la question de trop"
    assert "Activer check (reglages" in sortie, "le `false` de init, lui, n'est pas un refus"
    assert "coupe par toi" in next(ligne for ligne in sortie.splitlines() if "check --deploy" in ligne)
    assert f"check --deploy : {NOTE}" in sortie
    assert "1 coupe(s) par toi ; " in status, "les autres attendent toujours une reponse"
    assert "1 coupe(s) par toi" in rapport and f"`deploy` — Django check --deploy : {NOTE}" in rapport
    assert "deploy = true" not in rapport, "le rapport conseillait de le rallumer"


def test_status_ne_met_plus_dans_a_faire_ce_qu_on_a_refuse(projet):
    _regler(projet, "\n".join(f"{cle} = false  # non merci" for cle in config.ROLES_DES_CONTROLES))

    status = _lintorn(projet, "status")

    assert "disponible(s) pas actif(s)" not in status
    assert "pour activer ce qui s'applique ici" not in status


def test_la_config_que_init_vient_d_ecrire_n_est_faite_d_aucun_refus(projet):
    """Un texte de `init` qu'on ne reconnaîtrait pas couperait la proposition à tous les nouveaux venus."""
    _lintorn(projet, "init")
    assert "deploy         = false   # check --deploy" in (
        projet / ".lintorn" / "config.toml").read_text(encoding="utf-8")

    sortie = _lintorn(projet, "outils")

    assert "coupe par toi" not in sortie.lower()
    assert "Activer check --deploy" in sortie


def test_un_outil_coupe_n_est_ni_installe_ni_dit_toujours_actif(projet):
    """`ruff = false`, et le tableau affichait « toujours actif »."""
    _regler(projet, "ruff = false\ncode_mort = false  # trop de bruit")

    sortie = _lintorn(projet, "outils")
    ligne = {nom: next(vue for vue in sortie.splitlines() if vue.startswith(f"    Python  {nom}"))
             for nom in ("ruff", "vulture", "pytest")}

    assert "coupe par toi" in ligne["ruff"] and "absent" in ligne["ruff"]
    assert "absent" in ligne["vulture"] and "MANQUANT" in ligne["pytest"]
    assert "    vulture : trop de bruit\n" in sortie and "    ruff\n" in sortie


def test_un_outil_refuse_n_est_pas_propose_a_l_installation(monkeypatch, capsys):
    monkeypatch.setattr(outils, "_refus_du_venv", lambda: None)
    monkeypatch.setattr(outils, "_oui", lambda _q: pytest.fail("rien a demander"))
    monkeypatch.setattr(config, "FRONTEND", None)
    commun = {"present": False, "fourni": False, "actif": False, "refus": "non merci", "role": "x"}
    monkeypatch.setattr(outils, "_outillage_du_projet", lambda: [
        {**commun, "ecosysteme": "Python", "nom": "vulture", "cle": "code_mort", "pip": "vulture", "sinon": None},
        {**commun, "ecosysteme": "Autres", "nom": "osv-scanner", "cle": "failles_osv", "pip": None,
         "sinon": "brew install osv-scanner"}])

    assert outils.installer_outils() == 0, "rien ne manque a qui n'en veut pas"
    assert "brew install" not in capsys.readouterr().out


@pytest.mark.parametrize("ligne, refus", [
    pytest.param("deploy = false  # non", {"deploy": "non"}, id="une note"),
    pytest.param("deploy = false", {"deploy": ""}, id="sans note : init en met toujours une"),
    pytest.param("  deploy=false#non", {"deploy": "non"}, id="espaces"),
    pytest.param("deploy = false\t#  check --deploy —  bruyant tant qu'on est en dev", {}, id="le texte de init"),
    pytest.param("deploy = false  # check --deploy — bruyant tant qu'on est en dev, et j'ai mieux",
                 {"deploy": "check --deploy — bruyant tant qu'on est en dev, et j'ai mieux"}, id="texte complete"),
    pytest.param("deploy = true  # enfin", {}, id="actif"),
    pytest.param("# deploy = false  # non", {}, id="commentee"),
    pytest.param("deploy = false  # check --deploy — bruyant tant qu'on est en dev\n[autre]\ndeploy = false  # non",
                 {}, id="la note d'une autre table"),
])
def test_ce_qui_est_un_refus_et_ce_qui_ne_l_est_pas(tmp_path, monkeypatch, ligne, refus):
    texte = f"[controles]\n{ligne}\n"
    (tmp_path / "config.toml").write_text(texte, encoding="utf-8")
    monkeypatch.setattr(config, "DOSSIER_LINTORN", tmp_path)
    monkeypatch.setattr(config, "FICHIERS_CONFIG_LUS", ["config.toml"])
    monkeypatch.setattr(config, "_actifs", tomllib.loads(texte)["controles"])

    assert config._notes_des_refus() == refus


def test_les_textes_deja_ecrits_par_init_restent_reconnus():
    """Des configs publiées les portent : en changer un ferait passer leurs `false` pour des refus."""
    assert config.ROLES_DES_CONTROLES == {
        "tests": "pytest — EXECUTE le code du projet",
        "tests_par_bloc": "en rapide, pytest attend que son dossier change",
        "django_check": "manage.py check — IMPORTE settings.py et les apps",
        "migrations": "makemigrations --check — meme import",
        "donnees_metier": "manage.py verifier_donnees — ouvre la BASE",
        "deploy": "check --deploy — bruyant tant qu'on est en dev",
        "code_mort": "vulture — consultatif, beaucoup de faux positifs",
        "failles": "pip-audit — sort sur le RESEAU",
        "failles_npm": "npm audit — sort sur le RESEAU",
        "failles_osv": "osv-scanner, les autres langages — sort sur le RESEAU",
    }
