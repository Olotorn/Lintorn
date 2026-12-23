"""La mémoire de l'assistant IA : ce qu'elle cite existe-t-il, et est-ce encore frais ?

Tout passe par `noyau.executer` : un contrôle appelé seul resterait vert sur
un câblage mort.
"""

from __future__ import annotations

import datetime
import os
import subprocess
import time

import pytest

from lintorn import cli, config, noyau
from lintorn.base import Resultat
from lintorn.controles.projet import menage_memoire
from lintorn.rapport import focus

HIER = datetime.date.today() - datetime.timedelta(days=1)
# Sous Windows, `st_ctime` est l'heure de création : la fraîcheur n'y lit que
# l'heure de modification, qu'une copie peut reculer.
SANS_WINDOWS = pytest.mark.skipif(os.name == "nt", reason="st_ctime = heure de creation")


def _git(projet, *arguments, date: str | None = None):
    env = {**os.environ}
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    subprocess.run(["git", "-c", "user.email=x@x", "-c", "user.name=x", *arguments],
                   cwd=projet, check=True, capture_output=True, env=env)


def _projet(tmp_path, monkeypatch, code: dict[str, str], date: str | None = None):
    projet = tmp_path / "projet"
    projet.mkdir()
    for nom, contenu in code.items():
        (projet / nom).write_text(contenu, encoding="utf-8")
    _git(projet, "init", "-q")
    _git(projet, "add", "-A")
    _git(projet, "commit", "-qm", "un", date=date)
    memoire = tmp_path / "memoire"
    memoire.mkdir()
    monkeypatch.setattr(config, "RACINE", projet)
    monkeypatch.setattr(config, "SOUS_GIT", True)
    monkeypatch.setattr(config, "RACINES_RESOLUTION", [projet])
    monkeypatch.setattr(config, "MEMOIRE_IA", memoire)
    monkeypatch.setattr(config, "MEMOIRE_PAR_RESSEMBLANCE", False)
    monkeypatch.setattr(config, "COMMANDES", [])
    return projet, memoire


def _controle(monkeypatch, nom: str, titre: str):
    monkeypatch.setattr(config, "CONTROLES_INTERNES", {nom: True})
    return next(r for r in noyau.executer() if r.titre.startswith(titre))


def _memoire_ia(monkeypatch):
    return _controle(monkeypatch, "memoire_ia", "Memoire IA")


def _fraicheur(monkeypatch):
    return _controle(monkeypatch, "fraicheur_memoire", "Fraicheur")


# ── Les fonctions citées ─────────────────────────────────────────────────────
def test_une_fonction_renommee_dans_le_code_est_signalee(tmp_path, monkeypatch):
    """`base._dossier_sur()` renommée `dossier_sur()` : la mémoire restait « OK »."""
    _, memoire = _projet(tmp_path, monkeypatch, {"base.py": "def dossier_sur():\n    pass\n"})
    (memoire / "fiche.md").write_text("Tout passe par `base._dossier_sur()`.\n", encoding="utf-8")

    resultat = _memoire_ia(monkeypatch)

    assert resultat.statut == "ALERTE"
    assert resultat.bloquant is False, "la memoire de l'IA ne bloque jamais un push"
    assert "base._dossier_sur()" in resultat.detail


def test_une_fonction_que_le_code_emploie_n_alerte_pas(tmp_path, monkeypatch):
    """`isatty()` vient de la bibliothèque standard : le projet s'en sert, elle existe."""
    _, memoire = _projet(tmp_path, monkeypatch, {
        "base.py": "import sys\n\ndef dossier_sur():\n    return sys.stdout.isatty()\n"})
    (memoire / "fiche.md").write_text(
        "`base.dossier_sur()` appelle `isatty()` et `sys.stdout.isatty()`.\n", encoding="utf-8")

    resultat = _memoire_ia(monkeypatch)

    assert resultat.statut == "OK"
    assert "3 fonction(s) citee(s)" in resultat.resume


def test_une_fonction_sans_module_inconnue_du_code_est_a_verifier(tmp_path, monkeypatch):
    """`fantome()` peut venir d'une autre bibliothèque : un doute, pas un mensonge."""
    _, memoire = _projet(tmp_path, monkeypatch, {"base.py": "x = 1\n"})
    (memoire / "fiche.md").write_text("Penser a `fantome()`.\n", encoding="utf-8")

    resultat = _memoire_ia(monkeypatch)

    assert resultat.statut == "VERIF"
    assert "fantome()" in resultat.detail


def test_la_doc_ne_fait_pas_exister_la_fonction_qu_elle_cite(tmp_path, monkeypatch):
    """L'index ne lit que le code : sinon la doc qui cite un nom le ferait exister."""
    projet, _ = _projet(tmp_path, monkeypatch, {
        "noyau.py": "def executer():\n    pass\n",
        "CLAUDE.md": "Tout part de `noyau.partie()`.\n",
        "NOTES.md": "Voir aussi `noyau.partie()` et partie.\n"})
    monkeypatch.setattr(config, "DOCS_A_VERIFIER", [projet / "CLAUDE.md", projet / "NOTES.md"])
    monkeypatch.setattr(config, "DOCS_ECARTES", {})

    resultat = _controle(monkeypatch, "doc_vs_code", "Doc vs code")

    assert resultat.statut == "ALERTE"
    assert resultat.bloquant is True, "dans la doc du depot, un nom faux bloque comme un chemin faux"
    assert "noyau.partie()" in resultat.detail


# ── La fraîcheur ─────────────────────────────────────────────────────────────
def _fiche(memoire, verifie_le: str):
    (memoire / "fiche.md").write_text(
        f"---\nname: x\nverifie_le: {verifie_le}\n---\nLe code vit dans `app.py`.\n",
        encoding="utf-8")


def test_du_code_cite_modifie_sans_commit_rend_la_fiche_suspecte(tmp_path, monkeypatch):
    """`git log` ne voit que les commits : du code réécrit et pas commité laissait la fiche fraîche."""
    projet, memoire = _projet(tmp_path, monkeypatch, {"app.py": "a = 1\n"},
                              date=f"{HIER} 08:00:00")
    _fiche(memoire, f"{HIER} 09:00")
    (projet / "app.py").write_text("a = 2\n", encoding="utf-8")

    resultat = _fraicheur(monkeypatch)

    assert resultat.statut == "VERIF"
    assert "pas encore commite" in resultat.detail
    assert "app.py" in resultat.detail


def test_le_focus_nomme_les_fiches_une_ligne_par_fichier_pousse(tmp_path, monkeypatch):
    """Trois fiches citent `CLAUDE.md` : le focus le répétait trois fois, sans dire quelle
    fiche relire, et comptait celui de la racine quand on poussait celui de `api/`."""
    projet, memoire = _projet(tmp_path, monkeypatch, {"CLAUDE.md": "un\n"}, date=f"{HIER} 08:00:00")
    (projet / "api").mkdir()
    (projet / "api" / "CLAUDE.md").write_text("deux\n", encoding="utf-8")
    _git(projet, "add", "-A")
    _git(projet, "commit", "-qm", "deux", date=f"{HIER} 08:00:00")
    monkeypatch.setattr(config, "PREFIXES_PROJET", ["api/"])
    for nom in ("a", "b", "c"):
        (memoire / f"{nom}.md").write_text(
            f"verifie_le: {HIER} 09:00\n\nVoir `CLAUDE.md` et `api/CLAUDE.md`.\n", encoding="utf-8")
    for fichier in ("CLAUDE.md", "api/CLAUDE.md"):
        (projet / fichier).write_text("change\n", encoding="utf-8")

    vu = focus.focus_sur([_fraicheur(monkeypatch)], ["api/CLAUDE.md"])

    # Aucun contrôle n'a LU le fichier ici : seul ce que le focus cite est en jeu.
    citations = [ligne for ligne in vu.detail.splitlines() if "Fraicheur memoire" in ligne]
    assert len(citations) == 1, vu.detail
    assert citations[0].endswith("api/CLAUDE.md : cité par 3 fiche(s) à relire (a.md, b.md, c.md)")


def test_un_nom_seul_vaut_pour_tous_et_point_barre_pour_celui_de_la_racine(tmp_path, monkeypatch):
    """« les `CLAUDE.md` » en désigne plusieurs : le doute reste, et le rapport dit comment le lever."""
    projet, memoire = _projet(tmp_path, monkeypatch, {"CLAUDE.md": "un\n"}, date=f"{HIER} 08:00:00")
    (projet / "api").mkdir()
    (projet / "api" / "CLAUDE.md").write_text("deux\n", encoding="utf-8")
    _git(projet, "add", "-A")
    _git(projet, "commit", "-qm", "deux", date=f"{HIER} 08:00:00")
    (projet / "api" / "CLAUDE.md").write_text("change\n", encoding="utf-8")

    def cite(nom):
        (memoire / "fiche.md").write_text(
            f"verifie_le: {HIER} 09:00\n\nLa règle est dans `{nom}`.\n", encoding="utf-8")
        return _fraicheur(monkeypatch)

    seul = cite("CLAUDE.md")
    assert seul.statut == "VERIF", seul.resume
    assert "écris `./CLAUDE.md` dans la fiche" in seul.detail

    assert cite("./CLAUDE.md").statut == "OK", "un autre CLAUDE.md a change, pas celui de la racine"
    (projet / "CLAUDE.md").write_text("change\n", encoding="utf-8")
    racine = cite("./CLAUDE.md")
    assert racine.statut == "VERIF", racine.resume
    assert "écris `./" not in racine.detail, "rien a lever : la fiche dit deja lequel"


def test_le_focus_ne_compte_pas_ce_que_la_doc_vs_code_n_a_pas_su_juger(tmp_path, monkeypatch):
    """Un `.env` gitignoré n'est « ni juste ni faux » : le compter à vérifier au push
    fabriquait un doute que rien ne peut lever. Un vrai chemin mort, lui, reste compté."""
    projet, _ = _projet(tmp_path, monkeypatch, {
        ".gitignore": ".env\n", "app.py": "", "util.py": "",
        "LISEZ.md": "Copier `conf/.env`, voir `app.py`, `util.py` et `api/disparu.py`.\n"})
    monkeypatch.setattr(config, "PREFIXES_PROJET", [])
    monkeypatch.setattr(config, "DOCS_A_VERIFIER", [projet / "LISEZ.md"])
    monkeypatch.setattr(config, "DOCS_ECARTES", {"exclus": ["vieux.md"]})
    resultat = _controle(monkeypatch, "doc_vs_code", "Doc vs code")
    assert "gitignore : fichier local" in resultat.detail, "le cas a tester a disparu"

    vu = focus.focus_sur([resultat], ["LISEZ.md", "vieux.md"])

    assert vu.resume.startswith("1 defaut(s) dans 2 fichier(s)"), vu.resume + vu.detail
    assert "disparu.py" in vu.detail
    assert "gitignore : fichier local" not in vu.detail


def _relire(memoire, cite: str = "`app.py`") -> None:
    """La fiche relue maintenant : ce qui a été écrit avant tombe dans la seconde d'avant.

    De vraies heures, jamais un `os.utime` : la fraîcheur ne croit pas une
    heure de modification qu'on peut reculer.
    """
    time.sleep(1.1)
    (memoire / "fiche.md").write_text(
        f"---\nname: x\nverifie_le: {datetime.datetime.now():%Y-%m-%d %H:%M:%S}\n---\n"
        f"Le code vit dans {cite}.\n", encoding="utf-8")


def test_une_modification_anterieure_a_la_relecture_ne_compte_pas(tmp_path, monkeypatch):
    """Modifié AVANT la relecture, même pas commité : la fiche a été relue après."""
    projet, memoire = _projet(tmp_path, monkeypatch, {"app.py": "a = 1\n"})
    (projet / "app.py").write_text("a = 2\n", encoding="utf-8")
    _relire(memoire)

    resultat = _fraicheur(monkeypatch)

    assert resultat.statut == "OK", resultat.detail


@SANS_WINDOWS
def test_une_vieille_copie_posee_apres_la_relecture_rend_la_fiche_suspecte(tmp_path, monkeypatch):
    """`cp -p` pose l'heure de la source : un fichier remplacé après la relecture
    par une copie de trois jours passait pour écrit avant elle."""
    projet, memoire = _projet(tmp_path, monkeypatch, {"app.py": "a = 1\n", "b.py": "b = 1\n"})
    _relire(memoire, "`app.py` et `b.py`")
    trois_jours = time.time() - 3 * 86400
    for nom in ("app.py", "b.py"):
        (projet / nom).write_text("vieille = True\n", encoding="utf-8")
        os.utime(projet / nom, (trois_jours, trois_jours))
    _git(projet, "commit", "-qm", "copie", "--", "app.py")

    resultat = _fraicheur(monkeypatch)

    assert resultat.statut == "VERIF"
    assert "1 commit(s) depuis" in resultat.detail, resultat.detail
    assert "pas encore commite" in resultat.detail, "b.py, copie pas commitee"


def test_le_commit_d_un_collegue_tire_apres_la_relecture_la_rend_suspecte(tmp_path, monkeypatch):
    """`git log --since` lit la date du commit : celui d'un collègue, fait avant
    la relecture et tiré après, laissait la fiche fraîche pour toujours."""
    projet, memoire = _projet(tmp_path, monkeypatch, {"app.py": "a = 1\n"})
    collegue = tmp_path / "collegue"
    _git(tmp_path, "clone", "-q", str(projet), str(collegue))
    (collegue / "app.py").write_text("a = 'collegue'\n", encoding="utf-8")
    _git(collegue, "commit", "-qam", "collegue")
    _relire(memoire)
    _git(projet, "pull", "-q", "--ff-only", str(collegue), "HEAD")

    resultat = _fraicheur(monkeypatch)

    assert resultat.statut == "VERIF", resultat.detail
    assert "change(s) par git depuis" in resultat.detail
    assert "`app.py`" in resultat.detail


def test_un_fichier_seulement_deplace_apres_la_relecture_ne_compte_pas(tmp_path, monkeypatch):
    """`git mv` change l'heure du fichier, pas son contenu : le journal de git le sait."""
    projet, memoire = _projet(tmp_path, monkeypatch, {"app.py": "a = 1\n"})
    _relire(memoire)
    (projet / "src").mkdir()
    _git(projet, "mv", "app.py", "src/app.py")
    _git(projet, "commit", "-qm", "deplace")

    resultat = _fraicheur(monkeypatch)

    assert resultat.statut == "OK", resultat.detail


def test_sans_journal_de_git_les_dates_des_commits_comptent(tmp_path, monkeypatch):
    """Un clone plus récent que la relecture, ou un journal coupé : on ne sait
    pas où était HEAD, et un commit daté d'après la relecture compte."""
    projet, memoire = _projet(tmp_path, monkeypatch, {"app.py": "a = 1\n"})
    _git(projet, "config", "core.logAllRefUpdates", "false")
    _git(projet, "reflog", "expire", "--expire=all", "--all")
    _relire(memoire)
    (projet / "app.py").write_text("a = 2\n", encoding="utf-8")
    _git(projet, "commit", "-qam", "deux")

    resultat = _fraicheur(monkeypatch)

    assert resultat.statut == "VERIF", resultat.detail
    assert "1 commit(s) depuis" in resultat.detail


def test_une_date_sans_heure_compte_toute_la_journee(tmp_path, monkeypatch):
    """`--since=<date>` se lisait « à l'heure qu'il est » : le verdict changeait selon l'heure."""
    _, memoire = _projet(tmp_path, monkeypatch, {"app.py": "a = 1\n"},
                         date=f"{HIER} 00:30:00")
    _fiche(memoire, str(HIER))

    resultat = _fraicheur(monkeypatch)

    assert resultat.statut == "VERIF"
    assert "toute la journee compte" in resultat.detail


def test_l_heure_ecrite_ne_compte_que_ce_qui_suit(tmp_path, monkeypatch):
    _, memoire = _projet(tmp_path, monkeypatch, {"app.py": "a = 1\n"},
                         date=f"{HIER} 00:30:00")
    _fiche(memoire, f"{HIER} 12:00")

    resultat = _fraicheur(monkeypatch)

    assert resultat.statut == "OK", resultat.detail


def _relu_puis_commite(tmp_path, monkeypatch, avant: list[str], apres: list[str]):
    """Les fichiers `avant` réécrits avant la relecture, `apres` après, puis un seul commit."""
    projet, memoire = _projet(tmp_path, monkeypatch, {"app.py": "a = 1\n", "b.py": "b = 1\n"})
    for nom in avant:
        (projet / nom).write_text("change = True\n", encoding="utf-8")
    _relire(memoire, "`app.py` et `b.py`")
    for nom in apres:
        (projet / nom).write_text("change = True\n", encoding="utf-8")
    _git(projet, "commit", "-qam", "deux")
    return _fraicheur(monkeypatch)


def test_le_commit_de_ce_que_la_fiche_a_relu_ne_la_rend_pas_suspecte(tmp_path, monkeypatch):
    """Une fiche datée avant le commit qu'elle décrit devenait suspecte juste
    après lui : on finissait par ne plus la dater du tout."""
    resultat = _relu_puis_commite(tmp_path, monkeypatch, avant=["app.py"], apres=[])

    assert resultat.statut == "OK", resultat.detail


def test_le_commit_de_ce_qui_a_change_apres_la_relecture_compte(tmp_path, monkeypatch):
    resultat = _relu_puis_commite(tmp_path, monkeypatch, avant=["app.py"], apres=["b.py"])

    assert resultat.statut == "VERIF"
    assert "1 commit(s) depuis" in resultat.detail
    assert "`b.py`" in resultat.detail
    assert "`app.py`" not in resultat.detail, "app.py n'a pas bouge depuis la relecture"


def test_une_date_impossible_n_est_pas_une_date(tmp_path, monkeypatch):
    _, memoire = _projet(tmp_path, monkeypatch, {"app.py": "a = 1\n"})
    _fiche(memoire, "2026-02-31")

    resultat = _fraicheur(monkeypatch)

    assert resultat.statut == "VERIF"
    assert "1 sans date" in resultat.resume


# ── Ce qui n'est pas une affirmation sur le projet ───────────────────────────
def test_un_dossier_du_projet_nomme_os_n_en_fait_pas_un_module_du_projet(tmp_path, monkeypatch):
    """ruff a un dossier `os/` : `os.fdopen()` passait pour une fonction du projet, absente."""
    projet, memoire = _projet(tmp_path, monkeypatch, {"base.py": "x = 1\n"})
    (projet / "os").mkdir()
    (projet / "os" / "outil.py").write_text("y = 2\n", encoding="utf-8")
    _git(projet, "add", "-A")
    _git(projet, "commit", "-qm", "deux")
    (memoire / "fiche.md").write_text("Le projet appelle `os.fdopen()`.\n", encoding="utf-8")

    resultat = _memoire_ia(monkeypatch)

    assert resultat.statut == "VERIF", "un doute, pas un mensonge sur le projet"


def test_un_journal_de_versions_cite_ce_qui_existait_a_l_epoque(tmp_path, monkeypatch):
    """`CHANGES.rst` et `docs/release-notes/` citent des fonctions retirées depuis : c'est leur rôle."""
    projet, _ = _projet(tmp_path, monkeypatch, {
        "noyau.py": "def executer():\n    pass\n",
        "CHANGES.rst": "- Retire ``noyau.ancienne()``.\n"})
    (projet / "docs" / "release-notes").mkdir(parents=True)
    notes = projet / "docs" / "release-notes" / "version-3.7.md"
    notes.write_text("Remplace `noyau.vieille()`.\n", encoding="utf-8")
    monkeypatch.setattr(config, "DOCS_A_VERIFIER", [projet / "CHANGES.rst", notes])
    monkeypatch.setattr(config, "DOCS_ECARTES", {})

    resultat = _controle(monkeypatch, "doc_vs_code", "Doc vs code")

    assert resultat.statut == "VERIF", resultat.resume
    assert resultat.bloquant is False
    assert "journal de versions" in resultat.detail


def test_un_vieux_nom_reste_dans_un_reglage_ne_fait_pas_exister_la_fonction(tmp_path, monkeypatch):
    """`bouger_stock()` renommée partout dans le code, mais citée par un commentaire de
    `.lintorn/regles.toml` : la doc qui la citait restait verte."""
    projet, memoire = _projet(tmp_path, monkeypatch, {
        "stock.py": "def deplacer_stock():\n    pass\n",
        "pyproject.toml": "# voir stock.bouger_stock\n[project]\nname = 'x'\n"})
    (projet / ".lintorn").mkdir()
    (projet / ".lintorn" / "regles.toml").write_text(
        "# interdit hors de bouger_stock()\n", encoding="utf-8")
    _git(projet, "add", "-A")
    _git(projet, "commit", "-qm", "deux")
    monkeypatch.setattr(config, "DOSSIER_LINTORN", projet / ".lintorn")
    (memoire / "fiche.md").write_text("Le stock bouge par `stock.bouger_stock()`.\n",
                                      encoding="utf-8")

    resultat = _memoire_ia(monkeypatch)

    assert resultat.statut == "ALERTE", resultat.resume
    assert "stock.bouger_stock()" in resultat.detail


# ── La taille des fichiers IA ────────────────────────────────────────────────
def _fichiers_ia(tmp_path, monkeypatch, fichiers: dict[str, str], index: str | None = None,
                 non_supportees: list[tuple[str, str]] = ()):
    """Un projet dont les fichiers d'instructions IA sont `fichiers` ; `index` = le MEMORY.md."""
    projet = tmp_path / "projet"
    for nom, contenu in fichiers.items():
        (projet / nom).parent.mkdir(parents=True, exist_ok=True)
        (projet / nom).write_text(contenu, encoding="utf-8")
    projet.mkdir(exist_ok=True)
    memoire = None
    if index is not None:
        memoire = tmp_path / "memoire"
        memoire.mkdir()
        (memoire / "MEMORY.md").write_text(index, encoding="utf-8")
    monkeypatch.setattr(config, "RACINE", projet)
    monkeypatch.setattr(config, "DOCS_IA", sorted(projet / nom for nom in fichiers))
    monkeypatch.setattr(config, "MEMOIRE_IA", memoire)
    monkeypatch.setattr(config, "MEMOIRE_PAR_RESSEMBLANCE", False)
    monkeypatch.setattr(config, "IA_NON_SUPPORTEES", list(non_supportees))
    monkeypatch.setattr(config, "COMMANDES", [])
    return _controle(monkeypatch, "taille_ia", "Taille des fichiers IA")


def test_un_claude_md_a_85_pourcent_de_sa_limite_previent(tmp_path, monkeypatch):
    """Le cas vécu : un CLAUDE.md qui grossit, et Lintorn qui ne disait rien."""
    resultat = _fichiers_ia(tmp_path, monkeypatch, {"CLAUDE.md": "x" * 34_000})

    assert resultat.statut == "VERIF", resultat.resume
    assert resultat.bloquant is False
    assert "CLAUDE.md bientot sature" in resultat.resume
    assert "34 000 / 40 000 signes, 85 %" in resultat.resume
    assert "CLAUDE.md" in resultat.fichiers, "le focus du push doit pouvoir le nommer"


def test_un_claude_md_trop_long_est_en_alerte_sans_bloquer(tmp_path, monkeypatch):
    resultat = _fichiers_ia(tmp_path, monkeypatch, {"CLAUDE.md": "x" * 41_000})

    assert resultat.statut == "ALERTE", resultat.resume
    assert resultat.bloquant is False, "un fichier trop long se raccourcit, il ne bloque pas un push"
    assert "DEPASSE" in resultat.resume


def test_un_claude_md_court_est_au_vert_et_dit_ce_qu_il_a_mesure(tmp_path, monkeypatch):
    resultat = _fichiers_ia(tmp_path, monkeypatch, {"CLAUDE.md": "x" * 10_000})

    assert resultat.statut == "OK", resultat.resume
    assert "1 fichier(s) mesure(s)" in resultat.resume
    assert "25 %" in resultat.resume


def test_un_agents_md_accentue_se_mesure_en_octets_comme_codex(tmp_path, monkeypatch):
    """20 000 signes accentués font 40 000 octets : sous la limite en signes, déjà coupé par Codex."""
    resultat = _fichiers_ia(tmp_path, monkeypatch, {"AGENTS.md": "é" * 20_000})

    assert resultat.statut == "ALERTE", resultat.resume
    assert "octets" in resultat.resume


def test_deux_agents_md_sous_la_limite_la_depassent_ensemble(tmp_path, monkeypatch):
    """Codex lit la chaîne entière : la racine, puis le sous-dossier."""
    resultat = _fichiers_ia(tmp_path, monkeypatch, {
        "AGENTS.md": "x" * 20_000, "back/AGENTS.md": "x" * 15_000})

    assert resultat.statut == "ALERTE", resultat.resume
    assert resultat.resume.startswith("back/AGENTS.md DEPASSE")
    assert "avec les AGENTS.md des dossiers au-dessus" in resultat.detail
    assert "back/AGENTS.md" in resultat.fichiers


def test_un_fichier_sans_limite_publiee_n_est_jamais_dit_au_vert(tmp_path, monkeypatch):
    """Aucune limite pour GEMINI.md : en inventer une serait deviner, se taire serait mentir."""
    resultat = _fichiers_ia(tmp_path, monkeypatch, {"GEMINI.md": "x" * 100_000})

    assert resultat.statut == "INDISPONIBLE", resultat.resume
    assert "rien de mesure" in resultat.resume
    assert "GEMINI.md" in resultat.resume


def test_l_index_de_la_memoire_coupe_a_200_lignes(tmp_path, monkeypatch):
    """Au-delà de 200 lignes, Claude Code ne charge plus la suite de MEMORY.md, même courtes."""
    resultat = _fichiers_ia(tmp_path, monkeypatch, {}, index="- ligne\n" * 210)

    assert resultat.statut == "ALERTE", resultat.resume
    assert "MEMORY.md (memoire) DEPASSE" in resultat.resume
    assert "210 / 200 lignes" in resultat.resume
    assert not resultat.fichiers, "l'index vit hors du depot : aucun push ne le porte"


def test_sans_fichier_ia_ni_memoire_rien_n_est_mesure(tmp_path, monkeypatch):
    resultat = _fichiers_ia(tmp_path, monkeypatch, {})

    assert resultat.statut == "INDISPONIBLE", resultat.resume
    assert "rien a mesurer" in resultat.resume


def test_un_claude_md_pousse_pres_de_sa_limite_est_nomme_par_le_focus(tmp_path, monkeypatch):
    """Le focus le nomme, sans le compter LU : mesurer sa taille n'est pas vérifier ce qu'il dit."""
    resultat = _fichiers_ia(tmp_path, monkeypatch, {"CLAUDE.md": "x" * 34_000})
    assert focus.focus_sur([resultat], ["CLAUDE.md"]).statut == "INDISPONIBLE"

    lecteur = Resultat("Regles enoncees vs controlees", "OK", "rien a signaler")
    vu = focus.focus_sur([lecteur, resultat], ["CLAUDE.md"])
    assert vu.statut == "VERIF", vu.resume
    assert "Taille des fichiers IA" in vu.detail


def test_une_memoire_que_lintorn_ne_sait_pas_lire_est_annoncee(tmp_path, monkeypatch):
    """Un projet qui n'a que des règles Windsurf : Lintorn le dit, il ne se tait pas."""
    resultat = _fichiers_ia(tmp_path, monkeypatch, {},
                            non_supportees=[(".windsurfrules", "Windsurf")])

    assert resultat.statut == "INDISPONIBLE", resultat.resume
    assert "Windsurf : pas encore supporte par Lintorn" in resultat.resume
    assert ".windsurfrules" in resultat.detail


def test_a_cote_d_un_claude_md_mesure_la_memoire_non_supportee_reste_nommee(tmp_path, monkeypatch):
    resultat = _fichiers_ia(tmp_path, monkeypatch, {"CLAUDE.md": "x" * 1_000},
                            non_supportees=[(".cursor/rules/style.mdc", "Cursor")])

    assert resultat.statut == "OK", resultat.resume
    assert "Cursor : pas encore supporte par Lintorn (1 fichier(s))" in resultat.resume


def test_les_fichiers_d_assistants_non_supportes_sont_reperes(tmp_path, monkeypatch):
    """Repérés dans le dépôt ; pas dans des fixtures, ni quand `fichiers_ia` les fait lire."""
    noms = [".windsurfrules", "web/.cursor/rules/style.mdc", "tests/fixtures/.windsurfrules",
            ".clinerules/regles.md", "src/cursor.py", "README.md"]
    monkeypatch.setattr(config, "RACINE", tmp_path)
    monkeypatch.setattr(config, "_FICHIERS", [tmp_path / nom for nom in noms])
    monkeypatch.setattr(config, "_NOMS_IA", {"claude.md"})
    monkeypatch.setattr(config, "_CHEMINS_IA", [".clinerules/*"])

    assert config._ia_non_supportees() == [
        (".windsurfrules", "Windsurf"), ("web/.cursor/rules/style.mdc", "Cursor")]


# ── Le ménage de la mémoire ──────────────────────────────────────────────────
def _depot_qui_pousse(tmp_path, monkeypatch, push: list[str], distant: bool = True):
    """Un projet avec une mémoire, et un push par date de `push` (« 2026-01-01T10:00:00 »)."""
    projet = tmp_path / "projet"
    projet.mkdir()
    (projet / "CLAUDE.md").write_text("Consignes.\n", encoding="utf-8")
    _git(projet, "init", "-q")
    if distant:
        subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "distant.git")], check=True)
        _git(projet, "remote", "add", "origin", str(tmp_path / "distant.git"))
    for numero, date in enumerate(push):
        _git(projet, "commit", "-q", "--allow-empty", "-m", f"c{numero}", date=date)
        _git(projet, "push", "-q", "origin", "HEAD:main", date=date)
    lintorn = projet / ".lintorn"
    monkeypatch.setattr(config, "RACINE", projet)
    monkeypatch.setattr(config, "SOUS_GIT", True)
    monkeypatch.setattr(config, "SOMMET_GIT", projet)
    monkeypatch.setattr(config, "DOSSIER_LINTORN", lintorn)
    monkeypatch.setattr(config, "ETAT", lintorn / "etat.json")
    monkeypatch.setattr(config, "DOCS_IA", [projet / "CLAUDE.md"])
    monkeypatch.setattr(config, "MEMOIRE_IA", None)
    monkeypatch.setattr(config, "COMMANDES", [])
    monkeypatch.setattr(menage_memoire, "PUSH_AVANT_RAPPEL", 2)
    return projet


def _menage(monkeypatch):
    return _controle(monkeypatch, "menage_memoire", "Menage memoire IA")


def test_sans_menage_note_lintorn_le_rappelle_apres_assez_de_push(tmp_path, monkeypatch):
    _depot_qui_pousse(tmp_path, monkeypatch, ["2026-01-01T10:00:00", "2026-01-02T10:00:00"])

    resultat = _menage(monkeypatch)

    assert resultat.statut == "VERIF", resultat.resume
    assert resultat.bloquant is False
    assert "aucun menage note, 2 push" in resultat.resume
    assert "lintorn menage" in resultat.resume
    assert "Lintorn ne sait pas faire ce ménage" in resultat.detail


def test_seuls_les_push_d_apres_le_menage_comptent(tmp_path, monkeypatch, capsys):
    _depot_qui_pousse(tmp_path, monkeypatch, ["2026-01-01T10:00:00", "2026-01-02T10:00:00"])
    monkeypatch.setattr("sys.argv", ["lintorn", "menage"])
    assert cli.main() == 0
    assert "Menage de la memoire note le" in capsys.readouterr().out

    resultat = _menage(monkeypatch)

    assert resultat.statut == "OK", resultat.resume
    assert "0 push depuis" in resultat.resume
    assert "dernier menage le" in resultat.resume


def test_deux_branches_poussees_ensemble_font_un_seul_push(tmp_path, monkeypatch):
    projet = _depot_qui_pousse(tmp_path, monkeypatch, ["2026-01-01T10:00:00"])
    _git(projet, "branch", "autre")
    _git(projet, "commit", "-q", "--allow-empty", "-m", "deux", date="2026-01-02T10:00:00")
    _git(projet, "push", "-q", "origin", "HEAD:main", "autre:autre", date="2026-01-02T10:00:00")

    resultat = _menage(monkeypatch)

    assert "2 push" in resultat.resume, resultat.resume


def test_sans_depot_distant_le_rappel_ne_se_tait_pas_en_vert(tmp_path, monkeypatch):
    """Aucun push n'y est jamais noté : un « 0 push » au vert le serait pour toujours."""
    _depot_qui_pousse(tmp_path, monkeypatch, [], distant=False)

    resultat = _menage(monkeypatch)

    assert resultat.statut == "INDISPONIBLE", resultat.resume
    assert "aucun depot distant" in resultat.resume


def test_sans_memoire_il_n_y_a_rien_a_menager(tmp_path, monkeypatch, capsys):
    _depot_qui_pousse(tmp_path, monkeypatch, [])
    monkeypatch.setattr(config, "DOCS_IA", [])

    assert _menage(monkeypatch).statut == "INDISPONIBLE"
    monkeypatch.setattr("sys.argv", ["lintorn", "menage"])
    assert cli.main() == 1
    assert "rien a noter" in capsys.readouterr().out
    assert not config.ETAT.exists()
