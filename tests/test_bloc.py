"""Le tri par bloc : ne pas relancer ce dont rien n'a changé, sans jamais mentir.

Chaque test passe par `noyau.executer` ou `cli.main`, et compte les lancements
dans un fichier HORS du projet : c'est la suite qui dit si elle a tourné, pas
la ligne que Lintorn affiche.
"""

from __future__ import annotations

import datetime
import os
import subprocess
import sys
import tomllib

import pytest
from aides import _config_de

from lintorn import base, bloc, cli, confiance, config, noyau
from lintorn.outils import pytest as outil_pytest

LIENS = pytest.mark.skipif(os.name == "nt", reason="liens symboliques")

# Compte son passage, puis sort avec le code écrit dans `code.txt`.
SUITE = """import pathlib, sys
with open(sys.argv[1], "a") as f:
    f.write("x")
sys.exit(int(pathlib.Path("code.txt").read_text()))
"""


@pytest.fixture
def projet(tmp_path, monkeypatch):
    """Deux blocs, `api/` et `front/`, dans un vrai dépôt git où `.env` est ignoré."""
    vide = tmp_path / "gitconfig"
    vide.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(vide))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    racine = tmp_path / "projet"
    for nom, contenu in {
            ".gitignore": ".env\nvenv/\n.lintorn/\n", "README.md": "doc", "reglages.toml": "a = 1",
            ".env": "BASE=a", "api/suite.py": SUITE, "api/code.txt": "0", "api/vues.py": "x = 1",
            "api/.env": "CLE=a", "front/app.ts": "let x = 1",
            "api/venv/lib/python3.14/site-packages/django-5.0.dist-info/METADATA": "",
    }.items():
        (racine / nom).parent.mkdir(parents=True, exist_ok=True)
        (racine / nom).write_text(contenu, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(racine)], check=True)
    subprocess.run(["git", "add", "-A"], cwd=racine, check=True)
    lintorn = racine / ".lintorn"
    for nom, valeur in {
            "RACINE": racine, "SOUS_GIT": True, "SOMMET_GIT": racine, "DOSSIER_LINTORN": lintorn,
            "ETAT": lintorn / "etat.json", "RAPPORT": lintorn / "rapport.md",
            "RAPPORT_HTML": lintorn / "rapport.html", "HOOKS": lintorn / "hooks",
            "FICHIER_REGLES": lintorn / "regles.toml", "PY_RACINE": racine / "api",
            "PYTHON": sys.executable, "VENV_PROJET": racine / "api" / "venv",
            "CONTROLES_INTERNES": {}, "SOUCIS_CONFIG": [], "PROJET": {"controles": {}},
            "PARCOURS_COUPE": False}.items():
        monkeypatch.setattr(config, nom, valeur)
    monkeypatch.setattr(config, "COMMANDES", [{
        "cle": "suite", "titre": "Suite", "bloquant": True, "traduction": None, "lent": False,
        "cmd": [sys.executable, "suite.py", str(tmp_path / "compteur")],
        "cwd": racine / "api", "par_bloc": True}])
    return racine


def _passages(projet) -> int:
    compteur = projet.parent / "compteur"
    return len(compteur.read_text()) if compteur.exists() else 0


def _rapide():
    [resultat] = noyau.executer(rapide=True, par_bloc=True)
    return resultat


def test_un_bloc_inchange_n_est_pas_relance_et_ne_s_affiche_pas_ok(projet):
    premier, second = _rapide(), _rapide()

    assert premier.statut == "OK"
    assert _passages(projet) == 1, "rien n'a change : la suite ne devait pas repartir"
    assert second.statut == "INDISPONIBLE", "un outil qui n'a pas tourne n'est jamais [ OK ]"
    assert second.resume.startswith(bloc.NON_RELANCE)
    assert "rien n'a change dans api depuis le vert de" in second.resume


def _ecrire(nom, contenu):
    def changer(projet):
        (projet / nom).parent.mkdir(parents=True, exist_ok=True)
        (projet / nom).write_text(contenu, encoding="utf-8")
    return changer


@pytest.mark.parametrize("changer", [
    pytest.param(_ecrire("api/vues.py", "x = 2"), id="fichier modifie"),
    pytest.param(_ecrire("api/neuf.py", ""), id="fichier neuf, pas encore suivi"),
    pytest.param(lambda projet: (projet / "api/vues.py").unlink(), id="fichier supprime"),
    pytest.param(_ecrire("api/gabarits/page.html", "<p>"), id="gabarit"),
    pytest.param(_ecrire("api/.env", "CLE=b"), id=".env du bloc, ignore par git"),
    pytest.param(_ecrire(".env", "BASE=b"), id=".env de la racine"),
    pytest.param(_ecrire("reglages.toml", "a = 2"), id="reglage au-dessus du bloc"),
    pytest.param(_ecrire("api/venv/lib/python3.14/site-packages/django-6.0.dist-info/METADATA", ""),
                 id="paquet installe"),
])
def test_ce_que_la_suite_peut_lire_la_fait_repartir(projet, changer):
    _rapide()
    changer(projet)

    assert _rapide().statut == "OK"
    assert _passages(projet) == 2


@pytest.mark.parametrize("nom", ["front/app.ts", "README.md"])
def test_l_autre_bloc_et_la_doc_ne_font_rien_repartir(projet, nom):
    _rapide()
    _ecrire(nom, "autre chose")(projet)

    assert _rapide().resume.startswith(bloc.NON_RELANCE)
    assert _passages(projet) == 1


def test_un_python_remplace_sous_le_venv_fait_repartir(projet, monkeypatch):
    """Le système passe de 3.14 à 3.15 : le projet n'a pas bougé, tous ses tests sont cassés."""
    _rapide()
    vrai = bloc._date_de
    monkeypatch.setattr(bloc, "_date_de", lambda fichier: [*vrai(fichier), "3.15"])

    _rapide()

    assert _passages(projet) == 2


def test_un_rouge_repart_toujours_et_efface_le_vert_d_avant(projet):
    _rapide()
    _ecrire("api/code.txt", "1")(projet)
    assert [_rapide().statut, _rapide().statut] == ["ALERTE", "ALERTE"]
    assert _passages(projet) == 3, "un rouge ne se redit pas, il se relance"

    _ecrire("api/code.txt", "0")(projet)

    assert _rapide().statut == "OK"
    assert _passages(projet) == 4, "le vert d'avant le rouge ne vaut plus"


def test_une_suite_arretee_au_clavier_ne_laisse_pas_l_ancien_vert(projet, monkeypatch):
    """Une suite partie en boucle, arrêtée par Ctrl+C : le rapide suivant redirait le vert d'avant."""
    _rapide()

    def boucle(*_a, **_k):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(noyau, "lancer", boucle)
        with pytest.raises(KeyboardInterrupt):
            noyau.executer()

    assert _rapide().statut == "OK"
    assert _passages(projet) == 2


def test_un_fichier_change_pendant_la_suite_n_est_pas_retenu(projet):
    """Enregistré pendant que les tests tournaient, il n'a peut-être pas été testé."""
    _ecrire("api/suite.py", SUITE.replace("sys.exit", "open('trace.txt', 'a').write('x')\nsys.exit"))(projet)

    premier, second = _rapide(), _rapide()

    assert _passages(projet) == 2
    assert premier.statut == second.statut == "OK"
    assert "a change pendant la suite" in second.resume, "un tri qui ne prend jamais doit le dire"


@LIENS
def test_un_bloc_illisible_en_entier_est_relance_et_le_dit(projet):
    """Un dossier lié : git ne liste que le lien, son contenu changerait sans se voir."""
    (projet / "api" / "partage").symlink_to(projet / "front", target_is_directory=True)

    _rapide()

    assert "n'a pas pu etre lu en entier" in _rapide().resume
    assert _passages(projet) == 2


def test_un_vert_ne_vaut_que_pour_la_journee(projet):
    """Une échéance, un changement d'année : rien dans les fichiers ne le dit."""
    _rapide()
    notes = base.lire_etat()[bloc.CLE_ETAT]
    hier = datetime.datetime.now() - datetime.timedelta(days=1)
    notes["suite"]["quand"] = hier.isoformat(timespec="seconds")
    base.ecrire_etat(bloc.CLE_ETAT, notes)

    assert _rapide().statut == "OK"
    assert _passages(projet) == 2


def test_un_vert_note_ne_remplace_pas_l_accord(projet, monkeypatch):
    _rapide()
    monkeypatch.delenv(confiance.VARIABLE_CI)

    resultat = _rapide()

    assert resultat.resume.startswith("non lance")
    assert _passages(projet) == 1


def test_eteint_par_defaut(projet):
    del config.COMMANDES[0]["par_bloc"]

    assert [_rapide().statut, _rapide().statut] == ["OK", "OK"]
    assert _passages(projet) == 2
    assert bloc.CLE_ETAT not in base.lire_etat()


def _taper(monkeypatch, capsys, *mots, hook=False) -> tuple[int, str]:
    with monkeypatch.context() as patch:
        patch.setattr("sys.argv", ["lintorn", *mots])
        if hook:
            patch.setenv("LINTORN_HOOK", "1")
        code = cli.main()
    return code, capsys.readouterr().out


@pytest.mark.parametrize("mots, hook", [
    pytest.param(["--rapide"], True, id="push"),
    pytest.param(["--rapide", "--fichiers", "api/vues.py"], False, id="fichiers d'un hook ancien"),
    pytest.param([], False, id="audit complet"),
])
def test_le_push_et_l_audit_complet_relancent_tout(projet, monkeypatch, capsys, mots, hook):
    _taper(monkeypatch, capsys, "rapide")
    assert _passages(projet) == 1

    _, sortie = _taper(monkeypatch, capsys, *mots, hook=hook)

    assert _passages(projet) == 2
    assert bloc.NON_RELANCE not in sortie


def test_la_conclusion_nomme_ce_qui_n_a_pas_ete_relance(projet, monkeypatch, capsys):
    """« tous les controles bloquants sont au vert » par-dessus une suite qui n'a pas tourné."""
    _taper(monkeypatch, capsys, "rapide")

    code, sortie = _taper(monkeypatch, capsys, "rapide")

    assert code == 0
    assert "tous les controles bloquants sont au vert" not in sortie
    assert "1 outil(s) pas relance(s), rien n'a change depuis leur vert : Suite" in sortie
    assert "n'ont rien verifie" not in sortie and "AUCUN controle" not in sortie


def test_avec_le_vrai_pytest_et_son_bilan(projet, monkeypatch):
    """Le réglage du projet, la commande livrée, sa traduction, et le vert redit."""
    monkeypatch.setattr(config, "PROJET", {"controles": {"tests": True, "tests_par_bloc": True}})
    monkeypatch.setattr(config, "COMMANDES", [outil_pytest.commande()])
    _ecrire("api/test_a.py", "def test_a(): pass\ndef test_b(): pass\n")(projet)

    premier, second = _rapide(), _rapide()

    assert premier.resume == "2 test(s) passe(s)"
    assert second.resume.startswith(bloc.NON_RELANCE)
    assert second.resume.endswith(": 2 test(s) passe(s)"), "le vert redit garde son compte"


def test_la_config_dit_un_tri_sans_effet_ou_mal_ecrit(tmp_path):
    """Un réglage posé sur rien doit parler : l'utilisateur le croit en service."""
    lu = _config_de(tmp_path, {
        "pyproject.toml": "[project]\nname = 'x'\n", "a.py": "",
        ".lintorn/config.toml": (
            "[controles]\ntests_par_bloc = true\n"
            "[[commandes]]\ncle = 'vitest'\ncmd = ['npx']\npar_bloc = 'oui'\n")})

    assert any("tests_par_bloc = true, mais 'tests' ne tourne pas" in souci for souci in lu["soucis"])
    assert any("par_bloc n'accepte que true ou false" in souci for souci in lu["soucis"])


def test_la_config_accepte_le_tri(tmp_path):
    lu = _config_de(tmp_path, {
        "pyproject.toml": "[project]\nname = 'x'\n", "a.py": "",
        ".lintorn/config.toml": (
            "[controles]\ntests = true\ntests_par_bloc = true\n"
            "[[commandes]]\ncle = 'vitest'\ncmd = ['npx']\npar_bloc = true\n")})

    assert lu["soucis"] == []
    assert {"tests", "vitest"} <= set(lu["cles"])


# ─────────────────────────────────────────────────────────────────────────────
# `lintorn bloc` : l'allumer et l'éteindre sans rien abîmer dans la config
# ─────────────────────────────────────────────────────────────────────────────
CONFIG = """# mes reglages
[controles]
tests = true    # les vrais
deploy = false  # coupe expres

[[commandes]]
cle   = "vitest"
titre = "Tests front"
cmd   = [
    "npx", "vitest",
]
cwd   = "front"     # le front

[[commandes]]
cle   = 'mypy'
cmd   = ["mypy"]
# un mot de la fin

# [[commandes]]
# cle      = "exemple"
# par_bloc = false
"""


@pytest.fixture
def reglable(projet, monkeypatch):
    """pytest et deux commandes du projet, réglés dans un vrai config.toml."""
    fichier = projet / ".lintorn" / "config.toml"
    fichier.parent.mkdir(exist_ok=True)
    fichier.write_text(CONFIG, encoding="utf-8")
    monkeypatch.setattr(config, "FICHIERS_CONFIG_LUS", ["config.toml"])
    monkeypatch.setattr(confiance, "terminal", lambda: True)

    def relire():
        """Ce que Lintorn comprendrait au lancement suivant."""
        lu = tomllib.loads(fichier.read_text(encoding="utf-8"))
        monkeypatch.setattr(config, "PROJET", lu)
        monkeypatch.setattr(config, "COMMANDES", [outil_pytest.commande()])
        config.COMMANDES += config._commandes_du_projet()
        return fichier.read_text(encoding="utf-8")

    relire()
    return relire


def _repondre(monkeypatch, *reponses):
    suite = iter(reponses)
    monkeypatch.setattr("builtins.input", lambda _question: next(suite))


def _allumes() -> list[str]:
    return [entree["cle"] for entree in bloc.triables() if entree["par_bloc"]]


def test_lintorn_bloc_allume_ce_qu_on_choisit_et_ne_touche_a_rien_d_autre(reglable, monkeypatch, capsys):
    _repondre(monkeypatch, "o", "o", "")      # pytest, vitest, et mypy non : Entrée refuse

    code, sortie = _taper(monkeypatch, capsys, "bloc")
    texte = reglable()

    assert code == 0 and "Allume dans .lintorn/config.toml : Tests (pytest), Tests front" in sortie
    assert _allumes() == ["tests", "vitest"]
    ajoutees = [ligne for ligne in texte.splitlines() if ligne not in CONFIG.splitlines()]
    assert ajoutees == ["tests_par_bloc = true", "par_bloc = true"]
    assert [ligne for ligne in CONFIG.splitlines() if ligne not in texte.splitlines()] == []
    assert "# par_bloc = false" in texte, "l'exemple en commentaire n'est pas le bloc de mypy"


def test_lintorn_bloc_rm_l_eteint_et_oublie_les_verts(reglable, monkeypatch, capsys):
    _repondre(monkeypatch, "o", "o", "o")
    _taper(monkeypatch, capsys, "bloc")
    reglable()
    assert _allumes() == ["tests", "vitest", "mypy"]
    base.ecrire_etat(bloc.CLE_ETAT, {"tests": {"empreinte": "x"}})

    code, _ = _taper(monkeypatch, capsys, "bloc", "--rm")
    texte = reglable()

    assert code == 0 and _allumes() == []
    assert texte.count("par_bloc = false") == 4, "trois eteints, et l'exemple en commentaire intact"
    assert not base.lire_etat()[bloc.CLE_ETAT], "un vert garde repondrait pour des lancements qu'il n'a pas vus"


def test_lintorn_bloc_deja_allume_ne_demande_rien(reglable, monkeypatch, capsys):
    _repondre(monkeypatch, "o", "o", "o")
    _taper(monkeypatch, capsys, "bloc")
    avant = reglable()
    monkeypatch.setattr("builtins.input", lambda _q: pytest.fail("tout est deja allume"))

    code, sortie = _taper(monkeypatch, capsys, "bloc")

    assert code == 0 and "Deja allume : Tests front, dossier front" in sortie
    assert reglable() == avant


def test_sans_terminal_lintorn_bloc_dit_quoi_ecrire(reglable, monkeypatch, capsys):
    monkeypatch.setattr(confiance, "terminal", lambda: False)

    code, sortie = _taper(monkeypatch, capsys, "bloc")

    assert code == 1 and reglable() == CONFIG
    assert "tests_par_bloc = true   dans [controles]" in sortie
    assert 'par_bloc = true   dans [[commandes]] cle = "vitest"' in sortie


def test_une_config_d_une_forme_inattendue_n_est_pas_touchee(reglable, projet, monkeypatch, capsys):
    """Écrite en une ligne, la commande n'a pas de bloc à compléter : dire quoi taper, ne rien casser."""
    fichier = projet / ".lintorn" / "config.toml"
    en_ligne = 'commandes = [{cle = "vitest", cmd = ["npx"], cwd = "front"}]\n'
    fichier.write_text(en_ligne, encoding="utf-8")
    reglable()
    _repondre(monkeypatch, "", "o")

    code, sortie = _taper(monkeypatch, capsys, "bloc")

    assert code == 1 and fichier.read_text(encoding="utf-8") == en_ligne
    assert "n'a PAS ete modifie" in sortie and 'cle = "vitest"' in sortie


def test_lintorn_bloc_regle_aussi_un_pyproject(reglable, projet, monkeypatch, capsys):
    fichier = projet / "pyproject.toml"
    fichier.write_text('[project]\nname = "x"\n\n[tool.lintorn.controles]\ntests = true\n\n'
                       '[[tool.lintorn.commandes]]\ncle = "vitest"\ncmd = ["npx"]\n\n[tool.ruff]\n', encoding="utf-8")
    monkeypatch.setattr(config, "FICHIERS_CONFIG_LUS", ["pyproject.toml"])
    monkeypatch.setattr(config, "COMMANDES", [e for e in config.COMMANDES if e["cle"] != "mypy"])
    _repondre(monkeypatch, "o", "o")

    code, _ = _taper(monkeypatch, capsys, "bloc")
    lu = tomllib.loads(fichier.read_text(encoding="utf-8"))["tool"]

    assert code == 0
    assert lu["lintorn"]["controles"]["tests_par_bloc"] is True
    assert lu["lintorn"]["commandes"][0]["par_bloc"] is True and lu["ruff"] == {}


def test_lintorn_bloc_sans_rien_a_trier_le_dit(projet, monkeypatch, capsys):
    monkeypatch.setattr(config, "COMMANDES", [])

    code, sortie = _taper(monkeypatch, capsys, "bloc")

    assert code == 0 and "Rien a trier ici" in sortie
