# Lintorn
"""`lintorn menage` : noter que la mémoire de l'assistant vient d'être relue et nettoyée."""

from __future__ import annotations

import datetime

from .. import base, chemins, config
from ..controles.projet import menage_memoire


def noter() -> int:
    """Note l'heure du ménage dans `etat.json`. Ne dit « note » que s'il l'a relue sur le disque."""
    if config.MEMOIRE_IA is None and not config.DOCS_IA:
        print("Aucune memoire IA pour ce projet (ni fichier d'instructions comme CLAUDE.md,")
        print("ni memoire de Claude) : rien a noter.")
        return 1
    if base.etat_suivi_par_git():
        print(f"{chemins.relatif(config.ETAT)} est versionne : ce n'est pas l'etat de cette machine,")
        print("Lintorn ne l'ecrit pas. Rien n'a ete note.")
        return 1
    maintenant = datetime.datetime.now().replace(microsecond=0)
    base.ecrire_etat(menage_memoire.CLE_ETAT, maintenant.isoformat())
    if menage_memoire.dernier_menage() != maintenant:
        print(f"Le menage n'a PAS pu etre note : {chemins.relatif(config.ETAT)} n'a pas ete ecrit.")
        return 1
    print(f"Menage de la memoire note le {maintenant:%d/%m/%Y a %H:%M}.")
    print(f"Lintorn le rappellera apres {menage_memoire.PUSH_AVANT_RAPPEL} push.")
    print("Il te croit sur parole : il ne sait pas relire la memoire lui-meme.")
    return 0
