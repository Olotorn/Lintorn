"""Un venv CASSÉ : là, mais dont le Python a changé ou disparu sous lui.

La panne est banale : le système passe de Python 3.14 à 3.15. Lintorn affichait
le venv au vert et chaque outil « pas installé », et `lintorn outils` finissait
sur « No module named pip ». Les verdicts passent par le vrai programme, sur de
vrais venvs : la détection se joue à l'import de `config`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from lintorn import config
from lintorn.commandes import outils
from lintorn.config import python as detection
from lintorn.controles.outillage import python_projet

pytestmark = pytest.mark.skipif(os.name == "nt", reason="venvs faits de liens symboliques")

ICI = f"{sys.version_info[0]}.{sys.version_info[1]}"
AVANT = "3.9"       # Lintorn exige 3.11 : ce n'est jamais la version qui lance les tests


def _venv(dossier: Path, cfg: str, vise: Path | str, paquets_de: str | None) -> Path:
    (dossier / "bin").mkdir(parents=True)
    (dossier / "pyvenv.cfg").write_text(cfg, encoding="utf-8")
    (dossier / "bin" / "python").symlink_to(vise)
    if paquets_de:
        (dossier / "lib" / f"python{paquets_de}" / "site-packages" / "pip-25.0.dist-info").mkdir(parents=True)
    return dossier


def _change(dossier: Path) -> Path:
    """Créé pour 3.9, il lance maintenant le Python de cette machine."""
    return _venv(dossier, f"home = /usr/bin\nversion = {AVANT}.7\n", os.path.realpath(sys.executable), AVANT)


def _disparu(dossier: Path) -> Path:
    return _venv(dossier, f"version = {AVANT}.7\n", "/nulle/part/python3.9", AVANT)


@pytest.fixture
def projet(tmp_path):
    racine = tmp_path / "projet"
    (racine / ".lintorn").mkdir(parents=True)
    (racine / ".lintorn" / "config.toml").write_text(
        "[controles]\ntests = true\ncode_mort = true\n", encoding="utf-8")
    (racine / "requirements.txt").write_text("django\n", encoding="utf-8")
    (racine / "a.py").write_text("x = 1\n", encoding="utf-8")
    # De quoi faire tourner un contrôle : sans rien de vérifié, la conclusion est une autre.
    (racine / "README.md").write_text("Le code est dans `a.py`.\n", encoding="utf-8")
    return racine


def _lintorn(projet, *mots, **env) -> tuple[int, str]:
    environnement = {**os.environ, "LINTORN_RACINE": str(projet), "LINTORN_CONFIANCE": "oui", **env}
    environnement.pop("VIRTUAL_ENV", None)
    sortie = subprocess.run([sys.executable, "-m", "lintorn", *mots], cwd=projet, env=environnement,
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=False)
    assert "Traceback" not in sortie.stderr, sortie.stderr
    return sortie.returncode, sortie.stdout


def _ligne(sortie: str, titre: str) -> str:
    return next(ligne for ligne in sortie.splitlines() if titre in ligne)


def test_un_python_change_sous_le_venv_est_dit_et_refuse(projet):
    _change(projet / "venv")

    code, sortie = _lintorn(projet, "rapide")

    assert code == 1, "le push etait deja refuse par la pluie d'erreurs : il doit le rester"
    ligne = _ligne(sortie, "] Python du projet (venv)")
    assert ligne.startswith("[ !! ]")
    assert f"venv a ete cree pour Python {AVANT}, il lance Python {ICI} - a reconstruire" in ligne
    assert "n'est pas installe" not in sortie, "le conseil qui menait dans une impasse"
    for titre in ("Ruff", "Tests (pytest)", "Dependances vs venv"):
        assert "non lance : venv du projet casse" in _ligne(sortie, titre), titre


def test_un_python_disparu_n_est_plus_un_venv_absent(projet):
    """« aucun venv trouve - python3 -m venv .venv » faisait créer un second venv à côté du cassé."""
    _disparu(projet / "venv")

    code, sortie = _lintorn(projet, "rapide")
    code_push, push = _lintorn(projet, "rapide", LINTORN_HOOK="1")

    assert "venv vise python3.9, introuvable sur cette machine" in _ligne(sortie, "] Python du projet (venv)")
    assert "aucun venv" not in sortie
    assert code == 0, "un venv de conteneur vu depuis la machine a toujours cet aspect : pas de refus"
    assert code_push == 3 and "Ce push n'est PAS verifie en entier" in push, "mais jamais « Lintorn OK »"


def test_le_rapport_donne_les_commandes_et_pas_le_chemin_de_la_machine(projet):
    _change(projet / "venv")
    _lintorn(projet, "rapide")

    rapport = (projet / ".lintorn" / "rapport.md").read_text(encoding="utf-8")
    section = rapport.split("## [ !! ] Python du projet (venv)")[1].split("\n## ")[0]

    assert "python3 -m venv --clear venv\nvenv/bin/python -m pip install -r requirements.txt" in section
    assert str(projet) not in section


@pytest.mark.parametrize("casser", [_change, _disparu])
def test_la_commande_conseillee_repare_vraiment(tmp_path, casser):
    """Un conseil jamais essayé peut mener dans une impasse : celui d'avant le faisait."""
    if not shutil.which("python3"):
        pytest.skip("pas de python3 dans le PATH")
    venv = casser(tmp_path / "venv")
    avec_mp = pytest.MonkeyPatch()
    with avec_mp.context() as patch:
        patch.setattr(config, "RACINE", tmp_path)
        patch.setattr(config, "REQUIREMENTS", None)
        assert config._venv_casse(venv)
        creer = python_projet.reconstruire(config._venv_casse(venv))[0]

    assert creer == "python3 -m venv --clear venv"
    subprocess.run(["sh", "-c", creer], cwd=tmp_path, check=True, capture_output=True, timeout=60)

    assert config._venv_casse(venv) is None
    assert subprocess.run([venv / "bin" / "python", "-m", "pip", "--version"], check=False,
                          capture_output=True).returncode == 0


def test_lintorn_outils_n_essaie_pas_pip_et_dit_comment_reparer(projet):
    """« ECHEC ruff, No module named pip » : on croyait l'installation des outils en panne."""
    _change(projet / "venv")

    code, sortie = _lintorn(projet, "outils", "--oui")

    assert code == 1
    assert "ECHEC" not in sortie and "MANQUANT" not in sortie
    assert "venv casse" in _ligne(sortie, "lint Python")
    assert "python3 -m venv --clear venv" in sortie


def test_status_montre_le_venv_casse(projet):
    _change(projet / "venv")

    _, sortie = _lintorn(projet, "status")

    assert "venv casse" in _ligne(sortie, "Python  ")
    assert "lintorn outils" in sortie.split("A faire :")[1]


def test_un_venv_sain_a_cote_du_casse_sert_et_le_casse_est_nomme(projet):
    """Un vieux `venv/` oublié à côté du bon `.venv/` : refuser le push serait une gêne sans raison."""
    _change(projet / "venv")
    _venv(projet / ".venv", f"version = {ICI}.0\n", sys.executable, ICI)

    _, sortie = _lintorn(projet, "rapide")

    ligne = _ligne(sortie, "] Python du projet (venv)")
    assert ligne.startswith("[ OK ]")
    assert "venv du projet : .venv (venv est casse, laisse de cote)" in ligne


def test_un_venv_declare_et_casse_n_est_pas_dit_introuvable(projet, tmp_path):
    _change(tmp_path / "caches" / "env-api")
    with (projet / ".lintorn" / "config.toml").open("r+", encoding="utf-8") as flux:
        texte = flux.read()
        flux.seek(0)
        flux.write('venv = "../caches/env-api"\n' + texte)

    _, sortie = _lintorn(projet, "rapide")

    ligne = _ligne(sortie, "] Python du projet (venv)")
    assert "venv casse : ../caches/env-api a ete cree pour" in ligne
    assert "introuvable" not in ligne and str(tmp_path) not in ligne


# ─────────────────────────────────────────────────────────────────────────────
# Ce qui n'est PAS cassé : un faux rouge ici couperait tous les outils Python
# ─────────────────────────────────────────────────────────────────────────────
def _faux_python(tmp_path, nom: str) -> Path:
    fichier = tmp_path / "usr" / nom
    fichier.parent.mkdir(exist_ok=True)
    fichier.write_text("", encoding="utf-8")
    return fichier


@pytest.mark.parametrize("cfg, nom, paquets_de", [
    pytest.param("version = 3.14.8", "python3.14", "3.14", id="sain"),
    pytest.param("version = 3.14.8", "python3.15", "3.15", id="remis en etat par pip sans etre recree"),
    pytest.param("version = 3.14.8", "python3.15", None, id="venv vide : rien de perdu"),
    pytest.param("version = 3.14.8", "python", "3.14", id="version illisible dans le nom"),
    pytest.param("home = /usr/bin", "python3.15", "3.14", id="pyvenv.cfg sans version"),
    pytest.param("version_info = 3.15.1.final.0\nversion = 20.31.2", "python3.15", "3.15", id="virtualenv"),
])
def test_un_venv_qui_marche_ou_dont_on_ne_sait_rien_n_est_pas_dit_casse(tmp_path, cfg, nom, paquets_de):
    assert config._venv_casse(_venv(tmp_path / "venv", cfg, _faux_python(tmp_path, nom), paquets_de)) is None


def test_un_venv_repeuple_sans_etre_recree_marche_meme_avec_les_restes_de_l_ancien(tmp_path):
    """`ensurepip` puis `pip install` sous le nouveau Python : les paquets d'avant traînent, sans gêner."""
    venv = _venv(tmp_path / "venv", "version = 3.14.8", _faux_python(tmp_path, "python3.15"), "3.14")
    assert config._venv_casse(venv), "sans paquet sous 3.15, il est bien casse"

    (venv / "lib" / "python3.15" / "site-packages" / "pip-26.0.dist-info").mkdir(parents=True)

    assert config._venv_casse(venv) is None


def test_un_dossier_qui_n_est_pas_un_venv_n_est_pas_casse(tmp_path):
    (tmp_path / "env").mkdir()

    assert config._venv_casse(tmp_path / "env") is None


@pytest.mark.parametrize("cfg", ["version = 3.14.8", "uv = 0.9\nversion_info = 3.14.8"])
def test_les_versions_se_lisent_quel_que_soit_l_outil_qui_a_cree_le_venv(tmp_path, cfg):
    casse = config._venv_casse(_venv(tmp_path / "venv", cfg, _faux_python(tmp_path, "python3.15"), "3.14"))

    assert (casse.cree_pour, casse.lance) == ("3.14", "3.15")


def test_un_lien_qui_tourne_en_rond_ne_fait_pas_tomber_lintorn(tmp_path):
    venv = _venv(tmp_path / "venv", "version = 3.14.8", "python", None)

    assert config._venv_casse(venv).lance is None


def test_sous_windows_le_python_de_base_doit_etre_encore_la(tmp_path, monkeypatch):
    """Le Python du Microsoft Store vit dans un dossier que Windows refuse de lire : ce n'est pas une panne."""
    cfg = {"home": str(tmp_path)}
    assert detection._base_disparue(cfg) is False, "hors de Windows, la question ne se pose pas"

    monkeypatch.setattr(detection.sys, "platform", "win32")
    assert detection._base_disparue(cfg) is True
    (tmp_path / "python.exe").write_text("", encoding="utf-8")
    assert detection._base_disparue(cfg) is False

    def refuse(_chemin):
        raise PermissionError
    monkeypatch.setattr(detection.os, "lstat", refuse)
    assert detection._base_disparue(cfg) is False


def test_un_projet_uv_se_repare_avec_uv(tmp_path, monkeypatch):
    (tmp_path / "uv.lock").write_text("", encoding="utf-8")
    monkeypatch.setattr(config, "RACINE", tmp_path)

    casse = config.VenvCasse(tmp_path / ".venv", "3.14", "3.15", "python3.15")

    assert python_projet.reconstruire(casse) == ["uv sync", "lintorn outils"]


def test_le_venv_range_ailleurs_que_requirements_donne_un_chemin_relatif(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RACINE", tmp_path)
    monkeypatch.setattr(config, "REQUIREMENTS", tmp_path / "requirements.txt")

    commandes = python_projet.reconstruire(config.VenvCasse(tmp_path / "mon api" / "venv", "3.14", "3.15", ""))

    assert commandes == ["cd 'mon api'", "python3 -m venv --clear venv",
                         "venv/bin/python -m pip install -r ../requirements.txt", "lintorn outils"]


def test_outils_refuse_le_venv_casse_avant_de_poser_la_question(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "RACINE", tmp_path)
    monkeypatch.setattr(config, "VENV_PROJET", None)
    monkeypatch.setattr(config, "VENV_CASSE", config.VenvCasse(tmp_path / "venv", "3.14", "3.15", ""))
    monkeypatch.setattr(outils, "_oui", lambda _q: pytest.fail("rien a demander : rien ne peut s'installer"))

    assert outils._installer_pip([{"pip": "ruff", "role": "lint"}], sans_demander=False) is False
    assert "Rien ne peut y etre installe" in capsys.readouterr().out
