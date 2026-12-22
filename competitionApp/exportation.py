"""Export des statistiques en CSV (le chemin inverse de l'import : base -> fichier).

Format « une ligne par équipe et par match » : chaque match validé donne deux lignes,
une vue par chaque équipe. C'est le format le plus simple à analyser dans Excel
et à donner à un modèle de prédiction (une ligne = un exemple).
"""
import csv
import io

from django.utils import timezone

from .calendrier import bornes_saison, libelle_saison, saison_de
from .models import CHAMPS_IMPORTES, Match

ENTETES = [
    "date", "competition", "saison", "equipe", "adversaire", "lieu",
    "buts_pour", "buts_contre", "resultat",
    *CHAMPS_IMPORTES,
    "precision_tirs", "precision_passes",
]


def matchs_a_exporter(competition=None, saison=None):
    """Matchs validés (score définitif), du plus ancien au plus récent."""
    matchs = Match.objects.filter(
        valide_par__isnull=False, score_domicile__isnull=False, score_exterieur__isnull=False
    ).select_related("competition", "equipe_domicile", "equipe_exterieur").prefetch_related("statistiques")
    if competition is not None:
        matchs = matchs.filter(competition=competition)
    if saison is not None:
        debut, fin = bornes_saison(saison)
        matchs = matchs.filter(date_heure__date__gte=debut, date_heure__date__lte=fin)
    return matchs.order_by("date_heure")


def lignes_export(matchs):
    """Deux lignes par match. Les colonnes de statistiques restent vides si elles n'ont
    pas été saisies ou importées pour ce match."""
    for match in matchs:
        stats = {stat.equipe_id: stat for stat in match.statistiques.all()}
        date = timezone.localtime(match.date_heure).date()
        for equipe, adversaire, pour, contre, lieu in (
            (match.equipe_domicile, match.equipe_exterieur, match.score_domicile, match.score_exterieur, "domicile"),
            (match.equipe_exterieur, match.equipe_domicile, match.score_exterieur, match.score_domicile, "exterieur"),
        ):
            resultat = "V" if pour > contre else "N" if pour == contre else "D"
            stat = stats.get(equipe.pk)
            valeurs = [getattr(stat, champ) for champ in CHAMPS_IMPORTES] if stat else [""] * len(CHAMPS_IMPORTES)
            precisions = [stat.precision_tirs, stat.precision_passes] if stat else ["", ""]
            yield [
                date.isoformat(), match.competition.nom, libelle_saison(saison_de(date)),
                equipe.nom, adversaire.nom, lieu, pour, contre, resultat,
                *valeurs, *["" if p is None else p for p in precisions],
            ]


def ecrire_csv(lignes):
    """Texte CSV avec « ; » (Excel en français) ; la première ligne contient les en-têtes."""
    tampon = io.StringIO()
    ecrivain = csv.writer(tampon, delimiter=";", lineterminator="\r\n")
    ecrivain.writerow(ENTETES)
    ecrivain.writerows(lignes)
    return tampon.getvalue()
