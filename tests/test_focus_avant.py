"""Le bilan d'un push : ce qu'il ajoute, et ce qui était déjà sur le distant.

Un fichier qui avait 7 fautes avant le push et 7 après sortait « en défaut » à
chaque push. De vrais dépôts, et un vrai `git push` pour le câblage.
"""

import os
import subprocess

import pytest
from aides import _regle
from test_hook import _envoyer, _projet_js

from lintorn import config, noyau
from lintorn.rapport import focus


@pytest.fixture
def projet(tmp_path, monkeypatch):
    """Un dépôt dont `origin/main` a déjà `style.md`, et ses trois fautes."""
    _regle(tmp_path, monkeypatch)       # motif « interdit » dans les .md
    monkeypatch.setattr(config, "COMMANDES", [])
    monkeypatch.setattr(config, "CONTROLES_INTERNES", {"regles_maison": True})
    monkeypatch.setattr(config, "PREFIXES_PROJET", [])

    class Projet:
        def git(self, *arguments):
            return subprocess.run(
                ["git", "-c", "user.name=x", "-c", "user.email=x@exemple.invalid",
                 "-c", "commit.gpgsign=false", *arguments], cwd=tmp_path, check=True,
                capture_output=True, text=True).stdout.strip()

        def commit(self, **fichiers):
            for nom, contenu in fichiers.items():
                (tmp_path / f"{nom}.md").write_text(contenu, encoding="utf-8")
            self.git("add", "-A")
            self.git("commit", "-q", "-m", "x")
            return self.git("rev-parse", "HEAD")

        def bilan(self, *fichiers, distant="origin"):
            return focus.focus_sur(noyau.executer(), [f"{nom}.md" for nom in fichiers],
                                   [self.git("rev-parse", "HEAD")], distant)

    projet = Projet()
    projet.git("init", "-q", "-b", "main")
    projet.git("update-ref", "refs/remotes/origin/main", projet.commit(style="interdit\n" * 3))
    return projet


def test_ce_qui_etait_deja_la_n_est_pas_un_defaut_du_push(projet):
    """Une ligne en plus, et les fautes déplacées plus bas : le push n'en ajoute aucune."""
    projet.commit(style="un titre\n\n" + "interdit\n" * 3)

    vu = projet.bilan("style")

    assert vu.statut == "VERIF", "jamais vert sur un défaut connu, jamais rouge pour de l'ancien"
    assert vu.resume.startswith("1 defaut(s) deja la avant ce push dans 1 fichier(s)"), vu.resume
    assert "DÉJÀ LÀ avant ce push" in vu.detail
    assert "style.md : interdit : 3" in vu.detail


def test_une_faute_de_plus_est_un_defaut_du_push(projet):
    projet.commit(style="interdit\n" * 5, neuf="interdit\n")

    vu = projet.bilan("style", "neuf")

    assert vu.statut == "ALERTE"
    assert vu.resume.startswith("2 defaut(s) dans 2 fichier(s)"), vu.resume
    assert "style.md : interdit : 5, dont 2 de plus avec ce push" in vu.detail
    assert "neuf.md : interdit : 1\n" in vu.detail + "\n"


def test_plusieurs_commits_pousses_se_comparent_au_distant_pas_entre_eux(projet):
    """La faute arrive au premier commit, le second n'y touche plus : elle part quand même."""
    projet.commit(style="interdit\n" * 4)
    projet.commit(style="interdit\n" * 4 + "fin\n")

    assert "dont 1 de plus avec ce push" in projet.bilan("style").detail


def test_une_fusion_ne_fait_pas_passer_une_faute_neuve_pour_ancienne(projet):
    """`main` avait 3 fautes, la branche les a retirées : en remettre 2 est un ajout."""
    projet.git("checkout", "-q", "-b", "propre")
    projet.git("update-ref", "refs/remotes/origin/propre", projet.commit(style="propre\n"))
    projet.git("checkout", "-q", "main")
    projet.git("update-ref", "refs/remotes/origin/main", projet.commit(autre="rien\n"))
    projet.git("checkout", "-q", "propre")
    projet.git("merge", "-q", "-m", "fusion", "main")
    projet.commit(style="interdit\n" * 2)

    vu = projet.bilan("style")

    assert vu.statut == "ALERTE", vu.resume
    assert "style.md : interdit : 2" in vu.detail


@pytest.mark.parametrize("distant", ["inconnu", "https://exemple.invalid/x.git"])
def test_sans_rien_du_distant_rien_n_est_dit_ancien(projet, distant):
    """Premier push, ou push vers une adresse : on ne sait pas, donc on ne l'excuse pas."""
    projet.commit(style="un titre\n" + "interdit\n" * 3)

    vu = projet.bilan("style", distant=distant)

    assert vu.statut == "ALERTE"
    assert "DÉJÀ LÀ" not in vu.detail


@pytest.mark.skipif(os.name == "nt", reason="le hook est un script shell")
def test_un_vrai_push_dit_ce_qui_etait_deja_la(tmp_path, monkeypatch):
    """Le câblage : le hook donne le commit et le distant, l'audit les passe au focus."""
    depot = _projet_js(tmp_path, monkeypatch)
    regles = depot / ".lintorn" / "regles.toml"
    regles.write_text(regles.read_text(encoding="utf-8").replace("bloquant = true", "bloquant = false"),
                      encoding="utf-8")
    vieux = depot / "vieux.js"
    for numero, contenu in enumerate(("eval('1')\n", "// un mot\neval('1')\n")):
        vieux.write_text(contenu, encoding="utf-8")
        for commande in (["add", "-A"], ["commit", "-qm", str(numero)]):
            subprocess.run(["git", *commande], cwd=depot, check=True)
        pousse = _envoyer(depot, *(["--no-verify"] if numero == 0 else []))
        assert pousse.returncode == 0, pousse.stdout + pousse.stderr

    assert "1 defaut(s) deja la avant ce push" in pousse.stdout + pousse.stderr
