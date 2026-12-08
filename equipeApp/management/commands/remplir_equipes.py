"""Commande pour nettoyer et remplir la base avec des données réelles et complètes
pour toutes les équipes et présidents (sans affecter les matchs, compétitions ni séances existants).
"""
import io
from datetime import date, time, timedelta

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from PIL import Image, ImageDraw

from competitionApp.models import Match
from entraineurApp.models import Entrainement, Entraineur
from equipeApp.models import Equipe
from joueurApp.models import Joueur
from presidentApp.models import President
from scoutApp.models import RapportScouting, Recommandation, Scout
from staffApp.models import Staff


def _generer_avatar_png(nom_fichier, couleur_fond, couleur_accent, texte):
    img = Image.new("RGB", (240, 240), color=couleur_fond)
    draw = ImageDraw.Draw(img)
    draw.ellipse([16, 16, 224, 224], outline=couleur_accent, width=10)
    draw.rectangle([40, 96, 200, 144], fill=couleur_accent)
    draw.text((120, 120), texte, fill=couleur_fond, anchor="mm")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return ContentFile(buf.getvalue(), name=nom_fichier)


EQUIPES_CONFIG = [
    {
        "nom": "Espérance ST",
        "ville": "Tunis",
        "pays": "Tunisie",
        "niveau": "Pro",
        "date_creation": date(1919, 1, 15),
        "description": "Espérance Sportive de Tunis, doyen des clubs de la capitale fondé en 1919 à Bab Souika et évoluant au stade Hamadi-Agrebi de Radès.",
        "couleur": (180, 25, 25),
        "accent": (250, 204, 21),
        "code": "EST",
        "president_email": "president@devai.tn",
        "entraineur_email": "entraineur@devai.tn",
        "staff_emails": ["staff@devai.tn", "staff1@yalla.tn"],
        "scout_emails": ["scout1@yalla.tn", "scout.nord@yalla.tn"],
    },
    {
        "nom": "Club Africain",
        "ville": "Tunis",
        "pays": "Tunisie",
        "niveau": "Pro",
        "date_creation": date(1920, 10, 4),
        "description": "Club Africain, club omnisports historique de Tunis fondé en 1920 dans le quartier de Bab Jedid et évoluant au stade de Radès.",
        "couleur": (190, 20, 35),
        "accent": (255, 255, 255),
        "code": "CA",
        "president_email": "president.ca@yalla.tn",
        "entraineur_email": "entraineur1@yalla.tn",
        "staff_emails": ["staff1@yalla.tn", "staff@devai.tn"],
        "scout_emails": ["scout1@yalla.tn", "scout.sahel@yalla.tn"],
    },
    {
        "nom": "Étoile du Sahel",
        "ville": "Sousse",
        "pays": "Tunisie",
        "niveau": "Pro",
        "date_creation": date(1925, 5, 11),
        "description": "Étoile Sportive du Sahel, grand club tunisien et africain fondé en 1925 et évoluant au stade olympique de Sousse.",
        "couleur": (185, 28, 28),
        "accent": (255, 255, 255),
        "code": "ESS",
        "president_email": "president.sahel@yalla.tn",
        "entraineur_email": "coach.sahel@yalla.tn",
        "staff_emails": ["staff.sahel@yalla.tn"],
        "scout_emails": ["scout.sahel@yalla.tn"],
    },
    {
        "nom": "CS Sfaxien",
        "alias": "CS Sfaxienn",
        "ville": "Sfax",
        "pays": "Tunisie",
        "niveau": "Pro",
        "date_creation": date(1928, 5, 28),
        "description": "Club Sportif Sfaxien, institution phare du football du sud tunisien fondée en 1928 et évoluant au stade Taïeb-Mhiri de Sfax.",
        "couleur": (20, 24, 28),
        "accent": (212, 255, 58),
        "code": "CSS",
        "president_email": "president.sfax@yalla.tn",
        "entraineur_email": "coach.sfax@yalla.tn",
        "staff_emails": ["staff.sfax@yalla.tn"],
        "scout_emails": ["scout.sfax@yalla.tn"],
    },
    {
        "nom": "US Monastir",
        "ville": "Monastir",
        "pays": "Tunisie",
        "niveau": "Pro",
        "date_creation": date(1923, 3, 17),
        "description": "Union Sportive Monastirienne, club historique du littoral fondé en 1923 et évoluant au stade Mustapha-Ben-Jannet de Monastir.",
        "couleur": (21, 94, 180),
        "accent": (255, 255, 255),
        "code": "USM",
        "president_email": "president1@yalla.tn",
        "entraineur_email": "coach.monastir@yalla.tn",
        "staff_emails": ["staff@devai.tn"],
        "scout_emails": ["scout.sahel@yalla.tn"],
    },
    {
        "nom": "Stade Tunisien",
        "ville": "Le Bardo",
        "pays": "Tunisie",
        "niveau": "Pro",
        "date_creation": date(1948, 7, 7),
        "description": "Stade Tunisien, club formateur historique basé au Bardo depuis 1948 et évoluant au complexe sportif Hédi-Enneifer.",
        "couleur": (16, 110, 56),
        "accent": (220, 38, 38),
        "code": "ST",
        "president_email": "president.stade@yalla.tn",
        "entraineur_email": "coach.stade@yalla.tn",
        "staff_emails": ["staff.sfax@yalla.tn", "staff1@yalla.tn"],
        "scout_emails": ["scout.nord@yalla.tn", "scout1@yalla.tn"],
    },
    {
        "nom": "CA Bizertin",
        "ville": "Bizerte",
        "pays": "Tunisie",
        "niveau": "Semi-pro",
        "date_creation": date(1928, 7, 12),
        "description": "Club Athlétique Bizertin, premier club tunisien sacré en coupe continentale, fondé en 1928 et évoluant au stade du 15-Octobre.",
        "couleur": (202, 138, 4),
        "accent": (15, 23, 42),
        "code": "CAB",
        "president_email": "president.bizerte@yalla.tn",
        "entraineur_email": "coach.bizerte@yalla.tn",
        "staff_emails": ["staff.sfax@yalla.tn"],
        "scout_emails": ["scout.nord@yalla.tn"],
    },
    {
        "nom": "US Ben Guerdane",
        "ville": "Ben Guerdane",
        "pays": "Tunisie",
        "niveau": "Semi-pro",
        "date_creation": date(1936, 3, 1),
        "description": "Union Sportive de Ben Guerdane, club du sud-est tunisien fondé en 1936 et évoluant au stade du 7-Mars à Ben Guerdane.",
        "couleur": (180, 120, 10),
        "accent": (255, 255, 255),
        "code": "USBG",
        "president_email": "president.benguerdane@yalla.tn",
        "entraineur_email": "coach.benguerdane@yalla.tn",
        "staff_emails": ["staff.sahel@yalla.tn"],
        "scout_emails": ["scout.sfax@yalla.tn"],
    },
    {
        "nom": "AS Marsa",
        "ville": "La Marsa",
        "pays": "Tunisie",
        "niveau": "Amateur",
        "date_creation": date(1939, 2, 22),
        "description": "Avenir Sportif de La Marsa, club formateur de la banlieue nord fondé en 1939 et évoluant au stade Abdelaziz-Chtioui.",
        "couleur": (22, 101, 52),
        "accent": (250, 204, 21),
        "code": "ASM",
        "president_email": "president.marsa@yalla.tn",
        "entraineur_email": "coach.marsa@yalla.tn",
        "staff_emails": ["staff.marsa@yalla.tn"],
        "scout_emails": ["scout.centre@yalla.tn"],
    },
    {
        "nom": "JS Kairouanaise",
        "ville": "Kairouan",
        "pays": "Tunisie",
        "niveau": "Amateur",
        "date_creation": date(1942, 10, 10),
        "description": "Jeunesse Sportive Kairouanaise, club emblématique du centre tunisien fondé en 1942 et évoluant au stade Hamda-Laouani.",
        "couleur": (21, 128, 61),
        "accent": (255, 255, 255),
        "code": "JSK",
        "president_email": "president.kairouan@yalla.tn",
        "entraineur_email": "coach.kairouan@yalla.tn",
        "staff_emails": ["staff.kairouan@yalla.tn"],
        "scout_emails": ["scout.centre@yalla.tn"],
    },
]

PRESIDENTS_DATA = [
    {
        "email": "president@devai.tn",
        "prenom": "Hamdi",
        "nom": "Meddeb",
        "telephone": "+216 20 119 190",
        "nationalite": "Tunisienne",
        "date_naissance": date(1952, 4, 8),
        "date_debut_presidence": date(2007, 8, 14),
        "code": "HM",
        "couleur": (153, 27, 27),
    },
    {
        "email": "president.ca@yalla.tn",
        "prenom": "Mohsen",
        "nom": "Trabelsi",
        "telephone": "+216 22 192 010",
        "nationalite": "Tunisienne",
        "date_naissance": date(1966, 5, 14),
        "date_debut_presidence": date(2025, 7, 1),
        "code": "MT",
        "couleur": (185, 28, 28),
    },
    {
        "email": "president1@yalla.tn",
        "prenom": "Hédi",
        "nom": "Ben Salah",
        "telephone": "+216 22 310 440",
        "nationalite": "Tunisienne",
        "date_naissance": date(1972, 9, 12),
        "date_debut_presidence": date(2021, 9, 15),
        "code": "HB",
        "couleur": (21, 94, 180),
    },
    {
        "email": "president.sahel@yalla.tn",
        "prenom": "Foued",
        "nom": "Kacem",
        "telephone": "+216 24 192 505",
        "nationalite": "Tunisienne",
        "date_naissance": date(1971, 3, 21),
        "date_debut_presidence": date(2025, 9, 10),
        "code": "FK",
        "couleur": (170, 30, 30),
    },
    {
        "email": "president.sfax@yalla.tn",
        "prenom": "Mehdi",
        "nom": "Frikha",
        "telephone": "+216 29 192 805",
        "nationalite": "Tunisienne",
        "date_naissance": date(1975, 11, 18),
        "date_debut_presidence": date(2025, 2, 15),
        "code": "MF",
        "couleur": (30, 41, 59),
    },
    {
        "email": "president.stade@yalla.tn",
        "prenom": "Mohamed",
        "nom": "Mahjoub",
        "telephone": "+216 55 194 807",
        "nationalite": "Tunisienne",
        "date_naissance": date(1973, 4, 3),
        "date_debut_presidence": date(2021, 7, 15),
        "code": "MM",
        "couleur": (21, 101, 52),
    },
    {
        "email": "president.bizerte@yalla.tn",
        "prenom": "Ahmed",
        "nom": "Kondara",
        "telephone": "+216 21 192 807",
        "nationalite": "Tunisienne",
        "date_naissance": date(1968, 6, 12),
        "date_debut_presidence": date(2025, 11, 1),
        "code": "AK",
        "couleur": (161, 98, 7),
    },
    {
        "email": "president.benguerdane@yalla.tn",
        "prenom": "Chahreddine",
        "nom": "Aoun",
        "telephone": "+216 26 193 603",
        "nationalite": "Tunisienne",
        "date_naissance": date(1977, 2, 14),
        "date_debut_presidence": date(2024, 8, 10),
        "code": "CA",
        "couleur": (15, 118, 110),
    },
    {
        "email": "president.marsa@yalla.tn",
        "prenom": "Moez",
        "nom": "Gharbi",
        "telephone": "+216 27 193 902",
        "nationalite": "Tunisienne",
        "date_naissance": date(1974, 9, 25),
        "date_debut_presidence": date(2024, 6, 20),
        "code": "MG",
        "couleur": (22, 101, 52),
    },
    {
        "email": "president.kairouan@yalla.tn",
        "prenom": "Aymen",
        "nom": "Yazid",
        "telephone": "+216 28 194 210",
        "nationalite": "Tunisienne",
        "date_naissance": date(1980, 10, 10),
        "date_debut_presidence": date(2025, 1, 12),
        "code": "AY",
        "couleur": (21, 128, 61),
    },
    {
        "email": "president.libre@yalla.tn",
        "prenom": "Moncef",
        "nom": "Kallel",
        "telephone": "+216 50 320 910",
        "nationalite": "Tunisienne",
        "date_naissance": date(1983, 6, 19),
        "date_debut_presidence": date(2024, 1, 15),
        "code": "MK",
        "couleur": (79, 70, 229),
    },
]

ENTRAINEURS_EXTRA = [
    ("coach.sahel@yalla.tn", "Faouzi", "Benzarti", Entraineur.TypeEntraineur.PRINCIPAL),
    ("coach.sfax@yalla.tn", "Anis", "Boujelbene", Entraineur.TypeEntraineur.PRINCIPAL),
    ("coach.monastir@yalla.tn", "Lassaad", "Jarda", Entraineur.TypeEntraineur.PRINCIPAL),
    ("coach.stade@yalla.tn", "Maher", "Kanzari", Entraineur.TypeEntraineur.PRINCIPAL),
    ("coach.bizerte@yalla.tn", "Mondher", "Kebaier", Entraineur.TypeEntraineur.PRINCIPAL),
    ("coach.benguerdane@yalla.tn", "Chokri", "Khatoui", Entraineur.TypeEntraineur.PRINCIPAL),
    ("coach.marsa@yalla.tn", "Yamen", "Zelfani", Entraineur.TypeEntraineur.PRINCIPAL),
    ("coach.kairouan@yalla.tn", "Tarek", "Jani", Entraineur.TypeEntraineur.PRINCIPAL),
    ("coach.libre@yalla.tn", "Khaled", "Ben Yahia", Entraineur.TypeEntraineur.PRINCIPAL),
]

STAFF_EXTRA = [
    ("staff.sahel@yalla.tn", "Walid", "Baccouche"),
    ("staff.sfax@yalla.tn", "Amira", "Trigui"),
    ("staff.marsa@yalla.tn", "Skander", "Trabelsi"),
    ("staff.kairouan@yalla.tn", "Hichem", "Jebali"),
]

SCOUTS_EXTRA = [
    ("scout.nord@yalla.tn", "Kais", "Riahi", "Régional", "Défenseurs et milieux"),
    ("scout.sahel@yalla.tn", "Rim", "Masmoudi", "Professionnel", "Jeunes talents"),
    ("scout.sfax@yalla.tn", "Tarek", "Sellami", "National", "Attaquants"),
    ("scout.centre@yalla.tn", "Nabil", "Belhaj", "Régional", "Gardiens et défenseurs"),
]


class Command(BaseCommand):
    help = "Remplit toutes les équipes et présidents avec des données réelles (sans aucun 'Non assigné')."

    @transaction.atomic
    def handle(self, *args, **options):
        # 1. Nettoyer d'éventuels résidus de test invalides
        noms_invalides = ["ff", "cc", "mm", "Souha Gmati"]
        equipes_invalides = Equipe.objects.filter(nom__in=noms_invalides)
        if equipes_invalides.exists():
            Match.objects.filter(
                Q(equipe_domicile__in=equipes_invalides) | Q(equipe_exterieur__in=equipes_invalides)
            ).delete()
            equipes_invalides.delete()
        President.objects.filter(email="sasougmati@gmail.com").delete()

        # 2. Mettre à jour / créer les présidents
        presidents_map = {}
        for pdata in PRESIDENTS_DATA:
            pres = President.objects.filter(email=pdata["email"]).first()
            if pres is None:
                pres = President.objects.create_user(
                    email=pdata["email"],
                    password="Yalla!2026",
                    prenom=pdata["prenom"],
                    nom=pdata["nom"],
                    telephone=pdata["telephone"],
                    nationalite=pdata["nationalite"],
                    date_naissance=pdata["date_naissance"],
                    date_debut_presidence=pdata["date_debut_presidence"],
                )
            else:
                pres.prenom = pdata["prenom"]
                pres.nom = pdata["nom"]
                pres.telephone = pdata["telephone"]
                pres.nationalite = pdata["nationalite"]
                pres.date_naissance = pdata["date_naissance"]
                pres.date_debut_presidence = pdata["date_debut_presidence"]
                pres.is_active = True
            attendu_photo = f"pres_{pdata['code'].lower()}"
            if not pres.photo or "Capture_" in pres.photo.name or attendu_photo not in pres.photo.name:
                pres.photo = _generer_avatar_png(
                    f"{attendu_photo}.png",
                    pdata["couleur"],
                    (250, 204, 21),
                    pdata["code"],
                )
            pres.save()
            presidents_map[pdata["email"]] = pres

        # 3. Créer / récupérer entraîneurs, staff et scouts
        entraineurs_map = {e.email: e for e in Entraineur.objects.all()}
        for email, prenom, nom, typ in ENTRAINEURS_EXTRA:
            if email not in entraineurs_map:
                entraineurs_map[email] = Entraineur.objects.create_user(
                    email=email, password="Yalla!2026", prenom=prenom, nom=nom, type=typ, fonction="PRINCIPAL"
                )

        staff_map = {s.email: s for s in Staff.objects.all()}
        for email, prenom, nom in STAFF_EXTRA:
            if email not in staff_map:
                staff_map[email] = Staff.objects.create_user(
                    email=email, password="Yalla!2026", prenom=prenom, nom=nom
                )

        scouts_map = {sc.email: sc for sc in Scout.objects.all()}
        for email, prenom, nom, typ, spec in SCOUTS_EXTRA:
            if email not in scouts_map:
                scouts_map[email] = Scout.objects.create_user(
                    email=email, password="Yalla!2026", prenom=prenom, nom=nom, type=typ, specialite_scout=spec
                )

        # 4. Mettre à jour les 10 équipes avec données complètes et niveaux variés (Pro, Semi-pro, Amateur)
        equipes_map = {}
        for cfg in EQUIPES_CONFIG:
            eq = Equipe.objects.filter(nom=cfg["nom"]).first()
            if eq is None and cfg.get("alias"):
                eq = Equipe.objects.filter(nom=cfg["alias"]).first()
                if eq is not None:
                    eq.nom = cfg["nom"]
            if eq is None:
                eq = Equipe(nom=cfg["nom"], ville=cfg["ville"], pays=cfg["pays"])
            eq.ville = cfg["ville"]
            eq.pays = cfg["pays"]
            eq.niveau = cfg["niveau"]
            eq.date_creation = cfg["date_creation"]
            eq.description = cfg["description"]
            eq.president = presidents_map[cfg["president_email"]]
            if not eq.logo or "burndown" in eq.logo.name or "Capture_" in eq.logo.name:
                eq.logo = _generer_avatar_png(
                    f"logo_{cfg['code'].lower()}.png",
                    cfg["couleur"],
                    cfg["accent"],
                    cfg["code"],
                )
            eq.save()
            eq.staff.set([staff_map[e] for e in cfg["staff_emails"] if e in staff_map])
            eq.scouts.set([scouts_map[e] for e in cfg["scout_emails"] if e in scouts_map])

            coach = entraineurs_map.get(cfg["entraineur_email"])
            if coach:
                ancien = getattr(eq, "entraineur", None)
                if ancien and ancien.pk != coach.pk:
                    ancien.equipe = None
                    ancien.save()
                coach.equipe = eq
                coach.save()

            equipes_map[cfg["nom"]] = eq

        # 5. Garantir un gardien disponible sur les équipes Pro/Semi-pro (Espérance ST, Stade Tunisien, CS Sfaxien)
        gardiens_libres = list(
            Joueur.objects.filter(equipe__isnull=True, poste=Joueur.Poste.GARDIEN, statut=Joueur.Statut.DISPONIBLE).order_by("pk")
        )
        for nom_eq in ("Espérance ST", "Stade Tunisien", "CS Sfaxien"):
            eq = equipes_map.get(nom_eq)
            if eq and not eq.joueurs.filter(poste=Joueur.Poste.GARDIEN, statut=Joueur.Statut.DISPONIBLE).exists() and gardiens_libres:
                gb = gardiens_libres.pop(0)
                pris = set(eq.joueurs.values_list("numero_maillot", flat=True))
                gb.numero_maillot = 1 if 1 not in pris else next(n for n in range(1, 100) if n not in pris)
                gb.equipe = eq
                gb.save(update_fields=["equipe", "numero_maillot"])

        # Compléter l'effectif de CS Sfaxien à 5 joueurs minimum (tout en gardant MIL manquant pour le profil En progression)
        css = equipes_map.get("CS Sfaxien")
        if css and css.joueurs.count() < 5:
            renfort = Joueur.objects.filter(
                equipe__isnull=True,
                poste__in=[Joueur.Poste.DEFENSEUR, Joueur.Poste.ATTAQUANT],
                statut=Joueur.Statut.DISPONIBLE,
            ).order_by("pk").first()
            if renfort:
                pris = set(css.joueurs.values_list("numero_maillot", flat=True))
                if renfort.numero_maillot in pris or not renfort.numero_maillot:
                    renfort.numero_maillot = next(n for n in range(2, 100) if n not in pris)
                renfort.equipe = css
                renfort.save(update_fields=["equipe", "numero_maillot"])

        # 6. Statuts réalistes de blessure sur les équipes Amateur (AS Marsa, JS Kairouanaise) pour alertes Critiques réelles
        for nom_eq in ("AS Marsa", "JS Kairouanaise"):
            eq = equipes_map.get(nom_eq)
            if not eq:
                continue
            gb = eq.joueurs.filter(poste=Joueur.Poste.GARDIEN).first()
            if gb:
                gb.statut = Joueur.Statut.BLESSE
                gb.save(update_fields=["statut"])
            autres = list(eq.joueurs.exclude(poste=Joueur.Poste.GARDIEN).order_by("pk")[:2])
            for j in autres:
                j.statut = Joueur.Statut.BLESSE
                j.save(update_fields=["statut"])

        # 7. Affecter joueur1@yalla.tn à l'Espérance ST
        joueur1 = Joueur.objects.filter(email="joueur1@yalla.tn").first()
        est = equipes_map.get("Espérance ST")
        if joueur1 and est:
            pris = set(est.joueurs.exclude(pk=joueur1.pk).values_list("numero_maillot", flat=True))
            if joueur1.numero_maillot in pris or not joueur1.numero_maillot:
                joueur1.numero_maillot = 10 if 10 not in pris else next(n for n in range(1, 100) if n not in pris)
            joueur1.equipe = est
            joueur1.save()

        # 8. Entraînements, rapports de scouting et recommandations réelles si absents
        for nom_eq in ("Club Africain", "Espérance ST", "Stade Tunisien", "US Ben Guerdane"):
            eq = equipes_map.get(nom_eq)
            coach = getattr(eq, "entraineur", None) if eq else None
            if coach and not coach.entrainements.exists():
                Entrainement.objects.create(
                    entraineur=coach,
                    titre=f"Préparation tactique {eq.nom}",
                    date=date.today() - timedelta(days=2),
                    heure_debut=time(10, 0),
                    heure_fin=time(11, 30),
                    lieu=f"Centre {eq.ville}",
                    type=Entrainement.Type.ATTAQUE,
                    statut=Entrainement.Statut.TERMINE,
                )

        scout_defaut = scouts_map.get("scout1@yalla.tn") or Scout.objects.first()
        if scout_defaut and not RapportScouting.objects.exists():
            cibles = list(Joueur.objects.filter(equipe__in=[equipes_map["Club Africain"], equipes_map["Espérance ST"]])[:3])
            for j in cibles:
                RapportScouting.objects.create(
                    scout=scout_defaut,
                    joueur=j,
                    evaluation_technique=8.5,
                    evaluation_physique=8.0,
                    evaluation_tactique=8.5,
                    evaluation_mentale=8.0,
                    observations=f"Suivi régulier de {j.prenom} {j.nom} ({j.equipe.nom}).",
                )

        if not Recommandation.objects.exists():
            libres = list(Joueur.objects.filter(equipe__isnull=True, statut=Joueur.Statut.DISPONIBLE).order_by("pk"))
            scores_reco = [95.0, 91.0, 88.0, 84.0, 79.0]
            for idx, j in enumerate(libres[:5]):
                Recommandation.objects.create(
                    joueur=j,
                    score_compatibilite=scores_reco[idx],
                    statut=Recommandation.Statut.EN_ATTENTE,
                    justification=f"Profil libre {j.get_poste_display()} recommandé pour renforcer immédiatement le poste.",
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"Données réelles prêtes : {Equipe.objects.count()} équipes, "
                f"{President.objects.count()} présidents, {Entraineur.objects.count()} entraîneurs, "
                f"{Staff.objects.count()} staff, {Scout.objects.count()} scouts, {Joueur.objects.count()} joueurs."
            )
        )
