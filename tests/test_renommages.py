"""Un fichier cité mais renommé : Lintorn donne son nouveau nom, demandé à git.

Tout passe par `noyau.executer`, sur de vrais dépôts : ce que git appelle un
renommage ne se simule pas.
"""

import subprocess

import pytest
from test_banc_doc import _doc_vs_code

_CODE = "\n".join(f"ligne_{n} = {n}" for n in range(40)) + "\n"


@pytest.fixture
def depot(tmp_path):
    """Un dépôt vide, et de quoi y écrire, renommer, supprimer et commiter."""
    class Depot:
        racine = tmp_path

        def git(self, *arguments):
            subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@exemple.invalid",
                            "-c", "commit.gpgsign=false", *arguments],
                           cwd=tmp_path, capture_output=True, check=True)

        def ecrit(self, chemin, contenu=_CODE):
            cible = tmp_path / chemin
            cible.parent.mkdir(parents=True, exist_ok=True)
            cible.write_text(contenu, encoding="utf-8")

        def renomme(self, ancien, nouveau, commit=True):
            (tmp_path / nouveau).parent.mkdir(parents=True, exist_ok=True)
            self.git("mv", ancien, nouveau)
            if commit:
                self.commit()

        def commit(self):
            self.git("add", "-A")
            self.git("commit", "-q", "-m", "x")

    depot = Depot()
    depot.git("init", "-q")
    return depot


def test_un_fichier_renomme_est_signale_avec_son_nouveau_nom(depot):
    depot.ecrit("src/app.py")
    depot.commit()
    depot.renomme("src/app.py", "src/accueil.py")

    verdict = _doc_vs_code(depot.racine, {"README.md": "Tout part de `src/app.py`.\n"})

    assert verdict["statut"] == "ALERTE", verdict
    assert verdict["bloquant"] is True
    assert "`src/app.py` *(renommé en `src/accueil.py`)*" in verdict["detail"]


def test_plusieurs_renommages_a_la_suite_menent_au_dernier_nom(depot):
    depot.ecrit("src/a.py")
    depot.commit()
    depot.renomme("src/a.py", "src/b.py")
    depot.renomme("src/b.py", "coeur/é c.py")

    verdict = _doc_vs_code(depot.racine, {"README.md": "Voir `src/a.py:12-30`.\n"})

    assert "*(renommé en `coeur/é c.py`)*" in verdict["detail"], verdict


def test_un_git_mv_pas_encore_commite_est_vu(depot):
    depot.ecrit("src/app.py")
    depot.commit()
    depot.renomme("src/app.py", "src/accueil.py", commit=False)

    verdict = _doc_vs_code(depot.racine, {"README.md": "Tout part de `src/app.py`.\n"})

    assert "*(renommé en `src/accueil.py`)*" in verdict["detail"], verdict


def test_un_nouveau_nom_disparu_n_est_jamais_propose(depot):
    depot.ecrit("src/app.py")
    depot.commit()
    depot.renomme("src/app.py", "src/accueil.py")
    (depot.racine / "src/accueil.py").unlink()
    depot.commit()

    verdict = _doc_vs_code(depot.racine, {"README.md": "Tout part de `src/app.py`.\n"})

    assert verdict["statut"] == "ALERTE", verdict
    assert "renommé" not in verdict["detail"]


def test_un_nom_seul_parti_a_deux_endroits_donne_les_deux(depot):
    """`modeles.py` désignait deux fichiers : choisir l'un serait inventer."""
    depot.ecrit("ventes/modeles.py", _CODE)
    depot.ecrit("stock/modeles.py", _CODE.replace("ligne", "article"))
    depot.commit()
    depot.renomme("ventes/modeles.py", "ventes/facture.py")
    depot.renomme("stock/modeles.py", "stock/produit.py")

    verdict = _doc_vs_code(depot.racine, {
        "README.md": "Voir `modeles.py`, et surtout `stock/modeles.py`.\n"})

    assert ("`modeles.py` *(renommé en `stock/produit.py` ou `ventes/facture.py`)*"
            in verdict["detail"]), verdict
    assert "`stock/modeles.py` *(renommé en `stock/produit.py`)*" in verdict["detail"]


def test_un_nom_parti_partout_n_est_pas_propose(depot):
    for n in range(4):
        depot.ecrit(f"m{n}/modeles.py", _CODE.replace("ligne", f"mot{n}"))
    depot.commit()
    for n in range(4):
        depot.renomme(f"m{n}/modeles.py", f"m{n}/base.py")

    verdict = _doc_vs_code(depot.racine, {"README.md": "Voir `modeles.py`.\n"})

    assert verdict["statut"] == "ALERTE", verdict
    assert "renommé" not in verdict["detail"]


def test_un_nom_du_trajet_repris_est_propose_aussi(depot):
    """Le fichier passe par `src/app.py`, puis un nouveau `src/app.py` naît : lequel est visé ?"""
    depot.ecrit("web/app.py")
    depot.commit()
    depot.renomme("web/app.py", "src/app.py")
    depot.renomme("src/app.py", "src/coeur.py")
    depot.ecrit("src/app.py", "from .coeur import app\n")
    depot.commit()

    verdict = _doc_vs_code(depot.racine, {"README.md": "Voir `web/app.py`.\n"})

    assert "*(renommé en `src/app.py` ou `src/coeur.py`)*" in verdict["detail"], verdict


def test_un_nom_reutilise_suit_son_dernier_renommage(depot):
    """`a.py` devient `b.py`, puis un AUTRE `a.py` devient `c.py`."""
    depot.ecrit("src/a.py", _CODE)
    depot.commit()
    depot.renomme("src/a.py", "src/b.py")
    depot.ecrit("src/a.py", _CODE.replace("ligne", "article"))
    depot.commit()
    depot.renomme("src/a.py", "src/c.py")

    verdict = _doc_vs_code(depot.racine, {"README.md": "Voir `src/a.py`.\n"})

    assert "*(renommé en `src/c.py`)*" in verdict["detail"], verdict


def test_deux_fichiers_vides_ne_sont_pas_maries_au_hasard(depot):
    depot.ecrit("ancien/__init__.py", "")
    depot.commit()
    (depot.racine / "ancien/__init__.py").unlink()
    depot.ecrit("sans_rapport/vide.py", "")
    depot.commit()

    verdict = _doc_vs_code(depot.racine, {"README.md": "Voir `ancien/__init__.py`.\n"})

    assert verdict["statut"] == "ALERTE", verdict
    assert "renommé" not in verdict["detail"]


def test_un_dossier_renomme_n_excuse_pas_la_doc_qui_le_raconte(depot):
    """Tout ce que la doc cite a disparu : sans git, elle passe pour la doc d'un autre projet."""
    noms = ("un", "deux", "trois")
    for nom in noms:
        depot.ecrit(f"src/{nom}.py", _CODE.replace("ligne", nom))
    depot.commit()
    depot.renomme("src", "app")

    verdict = _doc_vs_code(depot.racine, {
        "ARCHITECTURE.md": " ".join(f"`src/{nom}.py`" for nom in noms) + "\n"})

    assert verdict["statut"] == "ALERTE", verdict
    assert verdict["bloquant"] is True
    assert "ne decrit pas ce projet" not in verdict["detail"]
    for nom in noms:
        assert f"*(renommé en `app/{nom}.py`)*" in verdict["detail"]


def test_un_fichier_supprime_reste_signale_sans_nouveau_nom(depot):
    depot.ecrit("src/app.py")
    depot.ecrit("src/reste.py", "x = 1\n")
    depot.commit()
    (depot.racine / "src/app.py").unlink()
    depot.commit()

    verdict = _doc_vs_code(depot.racine, {"README.md": "Tout part de `src/app.py`.\n"})

    assert verdict["statut"] == "ALERTE", verdict
    assert "renommé" not in verdict["detail"]
