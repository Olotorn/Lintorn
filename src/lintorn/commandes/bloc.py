# Lintorn
"""`lintorn bloc` : allumer ou éteindre le tri par bloc (voir `lintorn/bloc.py`)."""

from __future__ import annotations

import copy
import re
import tomllib

from .. import base, bloc, chemins, confiance, config
from . import outils


def allumer() -> int:
    """Une question par outil : seul l'utilisateur sait quelle commande est une suite de tests."""
    triables = bloc.triables()
    if not triables:
        print("Rien a trier ici : ni pytest actif, ni commande a toi ([[commandes]]).")
        if any(cle == "tests" for cle, _ in config.CONTROLES_DISPONIBLES):
            print("Pour activer les tests : lintorn outils")
        return 0
    allumes = [entree for entree in triables if entree.get("par_bloc")]
    eteints = [entree for entree in triables if not entree.get("par_bloc")]
    for entree in allumes:
        print(f"Deja allume : {_montrer(entree)}")
    if not eteints:
        print("Rien a faire. Pour l'eteindre : lintorn bloc --rm")
        return 0

    print("Tri par bloc : `lintorn rapide` ne relance un outil que si quelque chose a change")
    print("dans son dossier. Le push et l'audit complet, eux, relancent toujours tout.")
    if not confiance.terminal():
        print("\nAucun terminal pour poser la question : rien n'est change.")
        _a_la_main(eteints, True)
        return 1
    if any(entree.get("du_projet") for entree in eteints):
        print("\nPour tes commandes, dis oui seulement a une suite de tests : un outil qui")
        print("regarde ailleurs que dans son dossier (reseau, base) doit toujours repartir.")
    print()
    choisis = [entree for entree in eteints if outils._oui(f"Allumer pour {_montrer(entree)} ? [o/N] ")]
    if not choisis:
        print("Rien n'est change.")
        return 0
    return _poser(choisis, True)


def eteindre() -> int:
    """`lintorn bloc --rm` : tout repart à chaque `lintorn rapide`, comme avant."""
    allumes = [entree for entree in bloc.triables() if entree.get("par_bloc")]
    if not allumes:
        print("Rien a eteindre : le tri par bloc n'est allume pour aucun outil ici.")
        return 0
    code = _poser(allumes, False)
    if code == 0:
        # Un vert gardé répondrait, une fois le tri rallumé, pour des
        # lancements qu'il n'a pas vus.
        bloc.tout_oublier()
    return code


def _montrer(entree: dict) -> str:
    return f"{entree['titre']}, dossier {bloc.nom_du(entree)}"


def _reglage(entree: dict) -> tuple[str, str]:
    """(la table, la clé) qui règle cet outil : pytest a la sienne, une commande la porte."""
    return ("commandes", "par_bloc") if entree.get("du_projet") else ("controles", "tests_par_bloc")


def _a_la_main(entrees: list[dict], valeur: bool) -> None:
    print("A ecrire toi-meme dans ta config :")
    for entree in entrees:
        table, cle = _reglage(entree)
        ou = f"[[commandes]] cle = \"{entree['cle']}\"" if table == "commandes" else "[controles]"
        print(f"    {cle} = {str(valeur).lower():<6} dans {ou}")


def _poser(entrees: list[dict], valeur: bool) -> int:
    """Écrit le réglage de ces outils, et rien d'autre : relu et comparé AVANT d'écrire."""
    lieu = outils.fichier_de_config()
    if lieu is None:
        return 1
    fichier, prefixe = lieu
    try:
        texte = fichier.read_text(encoding="utf-8")
        attendu = copy.deepcopy(tomllib.loads(texte))
    except (OSError, ValueError) as erreur:
        print(f"{fichier.name} illisible ({erreur}) : rien n'est change.")
        return 1

    try:
        reglages = attendu
        for morceau in filter(None, prefixe.split(".")):
            reglages = reglages[morceau]
        for entree in entrees:
            table, cle = _reglage(entree)
            if table == "controles":
                texte = outils._activer_dans(texte, f"{prefixe}controles", cle, valeur)
                reglages.setdefault("controles", {})[cle] = valeur
            else:
                texte = _dans_la_commande(texte, f"{prefixe}commandes", entree["cle"], cle, valeur)
                next(brute for brute in reglages["commandes"]
                     if str(brute.get("cle", "")).strip() == entree["cle"])[cle] = valeur
        tenu = tomllib.loads(texte) == attendu
    except (tomllib.TOMLDecodeError, KeyError, TypeError, AttributeError, StopIteration):
        tenu = False
    if not tenu:
        print(f"{fichier.name} n'a PAS ete modifie : sa forme ne permet pas une retouche sure.")
        _a_la_main(entrees, valeur)
        return 1
    try:
        base.ecrire_fichier_du_projet(fichier, texte)
    except OSError as erreur:
        print(f"{fichier.name} n'a PAS ete modifie : {erreur}")
        return 1
    print(f"{'Allume' if valeur else 'Eteint'} dans {chemins.relatif(fichier)} : "
          + ", ".join(entree["titre"] for entree in entrees))
    return 0


def _dans_la_commande(texte: str, table: str, cle_commande: str, cle: str, valeur: bool) -> str:
    """`texte` avec `cle = valeur` dans le bloc `[[table]]` de cette commande. Une seule ligne bouge.

    Les lignes commentées ne sont pas reprises : le modèle de `lintorn init`
    laisse un exemple entier en commentaire, souvent juste sous le dernier vrai
    bloc, et c'est le sien qui serait décommenté.
    """
    lignes = texte.split("\n")      # pas `splitlines()`, voir `outils._activer_dans`
    rx_table = re.compile(rf"^\s*\[\[\s*{re.escape(table)}\s*\]\]\s*(#.*)?$")
    rx_nom = re.compile(r"""^\s*cle\s*=\s*(["'])(.*?)\1\s*(#.*)?$""")
    rx_cle = re.compile(rf"^(\s*{re.escape(cle)}\s*=\s*)(?:true|false)\b(.*)$")
    for debut, ligne in enumerate(lignes):
        if not rx_table.match(ligne):
            continue
        fin = next((n for n in range(debut + 1, len(lignes)) if outils._RX_ENTETE.match(lignes[n])),
                   len(lignes))
        noms = [trouve.group(2).strip() for n in range(debut + 1, fin)
                if (trouve := rx_nom.match(lignes[n]))]
        if noms != [cle_commande]:
            continue
        dernier = debut
        for n in range(debut + 1, fin):
            trouve = rx_cle.match(lignes[n])
            if trouve:
                lignes[n] = f"{trouve.group(1)}{str(valeur).lower()}{trouve.group(2)}"
                return "\n".join(lignes)
            if lignes[n].strip() and not lignes[n].lstrip().startswith("#"):
                dernier = n
        lignes.insert(dernier + 1, f"{cle} = {str(valeur).lower()}")
        return "\n".join(lignes)
    return texte
