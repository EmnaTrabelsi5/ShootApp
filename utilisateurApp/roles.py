"""Ce que chaque rôle peut faire dans YALLA."""
from django.urls import reverse

from .models import Utilisateur

R = Utilisateur.Role

# Rôles qui peuvent ajouter, modifier ou supprimer des joueurs
GERENT_JOUEURS = {R.PRESIDENT, R.ENTRAINEUR, R.ADMIN}

LIBELLES = {
    R.ADMIN: "Administrateur",
    R.PRESIDENT: "Président du club",
    R.ENTRAINEUR: "Entraîneur",
    R.STAFF: "Staff technique",
    R.SCOUT: "Scout",
    R.JOUEUR: "Joueur",
}


def est_admin(user):
    return user.is_authenticated and (user.is_superuser or user.role == R.ADMIN)


def est_president(user):
    return user.is_authenticated and user.role == R.PRESIDENT


def a_acces_dashboard(user):
    """Admin, Président et Entraîneur ont accès au tableau de bord de performance."""
    return user.is_authenticated and (est_admin(user) or est_president(user) or est_entraineur(user))


def est_entraineur(user):
    return user.is_authenticated and user.role == R.ENTRAINEUR


def peut_voir_entraineurs(user):
    """Admin, Président ou Entraîneur peuvent consulter les entraîneurs."""
    return user.is_authenticated and (est_admin(user) or est_president(user) or est_entraineur(user))


def peut_gerer_entraineurs(user):
    """Créer, réaffecter ou supprimer un entraîneur : réservé à l'Admin et au Président."""
    return user.is_authenticated and (est_admin(user) or est_president(user))


def peut_gerer_joueurs(user):
    return user.is_authenticated and (est_admin(user) or user.role in GERENT_JOUEURS)


def accueil_du_role(user):
    """Page d'arrivée après la connexion."""
    return reverse("comptes:dashboard") if a_acces_dashboard(user) else reverse("joueurs:liste")


# =============================================================================
# Droits d'accès par périmètre (équipe / club) — règles centralisées
# Utilisées par joueurApp, training, scoutApp, entraineurApp et le menu (base.html).
#   Admin      : tout
#   Président  : direction du club, consulte tout
#   Entraîneur : son équipe (équipe dont il est l'entraîneur, ou celle du coach principal
#                dont il est le staff) ; planifie et modifie les séances de son équipe
#   Joueur / Staff : leur équipe, en lecture
#   Scout      : scouting et recrutement
# =============================================================================


def _role(user):
    return getattr(user, "role", None) if getattr(user, "is_authenticated", False) else None


def est_direction(user):
    return est_admin(user) or est_president(user)


def equipe_de_l_entraineur(user):
    """Équipe d'un entraîneur : la sienne, sinon celle du coach principal dont il fait partie du staff."""
    if _role(user) != R.ENTRAINEUR:
        return None
    from entraineurApp.models import Entraineur

    coach = Entraineur.objects.select_related("equipe", "staff_de__equipe").filter(pk=user.pk).first()
    if coach is None:
        return None
    if coach.equipe_id:
        return coach.equipe
    if coach.staff_de_id and coach.staff_de.equipe_id:
        return coach.staff_de.equipe
    return None


def equipes_ids(user):
    """Identifiants des équipes de l'utilisateur ; None = toutes (Admin, Président)."""
    if est_direction(user):
        return None
    role = _role(user)
    if role == R.ENTRAINEUR:
        equipe = equipe_de_l_entraineur(user)
        return {equipe.pk} if equipe else set()
    if role == R.JOUEUR:
        from joueurApp.models import Joueur

        return set(Joueur.objects.filter(pk=user.pk, equipe__isnull=False).values_list("equipe_id", flat=True))
    if role == R.STAFF:
        from equipeApp.models import Equipe

        return set(Equipe.objects.filter(staff__pk=user.pk).values_list("pk", flat=True))
    if role == R.SCOUT:
        from equipeApp.models import Equipe

        return set(Equipe.objects.filter(scouts__pk=user.pk).values_list("pk", flat=True))
    return set()


# ---------- Joueurs ----------

def joueurs_visibles(user, qs=None):
    """Admin, Président et Scout : tous les joueurs. Entraîneur, Joueur, Staff : ceux de leur équipe."""
    from joueurApp.models import Joueur

    qs = Joueur.objects.all() if qs is None else qs
    if not getattr(user, "is_authenticated", False):
        return qs.none()
    if est_direction(user) or _role(user) == R.SCOUT:
        return qs
    return qs.filter(equipe_id__in=equipes_ids(user) or [])


def joueurs_gerables(user, qs=None):
    """Joueurs que l'utilisateur peut modifier ou supprimer."""
    from joueurApp.models import Joueur

    qs = Joueur.objects.all() if qs is None else qs
    if est_direction(user):
        return qs
    if _role(user) == R.ENTRAINEUR:
        return qs.filter(equipe_id__in=equipes_ids(user) or [])
    return qs.none()


def equipes_assignables(user):
    """Équipes proposées dans le formulaire joueur (un entraîneur : uniquement la sienne)."""
    from equipeApp.models import Equipe

    if est_direction(user):
        return Equipe.objects.order_by("nom")
    return Equipe.objects.filter(pk__in=equipes_ids(user) or []).order_by("nom")


# ---------- Entraîneurs ----------

def peut_voir_liste_entraineurs(user):
    """Liste complète des entraîneurs (/entraineurs/) : Admin et Président."""
    return est_direction(user)


# ---------- Séances (module training) ----------

def peut_voir_seances(user):
    return est_direction(user) or _role(user) in (R.ENTRAINEUR, R.JOUEUR, R.STAFF)


def peut_planifier_seances(user):
    """Créer / modifier / supprimer des séances : entraîneurs et admin."""
    return est_admin(user) or _role(user) == R.ENTRAINEUR


def seances_visibles(user, qs):
    """Une séance d'équipe n'est visible que par son club ; une séance sans équipe reste commune."""
    from django.db.models import Q

    if not peut_voir_seances(user):
        return qs.none()
    ids = equipes_ids(user)
    if ids is None:
        return qs
    return qs.filter(Q(equipe__isnull=True) | Q(equipe_id__in=ids))


def seances_modifiables(user, qs):
    """Admin : toutes. Entraîneur : celles de son équipe (et les séances communes sans équipe)."""
    from django.db.models import Q

    if est_admin(user):
        return qs
    if _role(user) != R.ENTRAINEUR:
        return qs.none()
    return qs.filter(Q(equipe__isnull=True) | Q(equipe_id__in=equipes_ids(user) or []))


def joueurs_convocables_ids(user):
    """Joueurs proposables à la convocation ; None = tous (admin, entraîneur sans équipe)."""
    if est_admin(user):
        return None
    if _role(user) != R.ENTRAINEUR:
        return set()   # joueurs, staff, président : ne convoquent personne (et ne voient pas l'effectif des autres clubs)
    equipe = equipe_de_l_entraineur(user)
    if equipe is None:
        return None
    from joueurApp.models import Joueur

    return set(Joueur.objects.filter(equipe=equipe).values_list("pk", flat=True))


# ---------- Scouting ----------

def peut_voir_scouting(user):
    return est_direction(user) or _role(user) in (R.ENTRAINEUR, R.SCOUT)


def peut_gerer_scouting(user):
    return est_admin(user) or _role(user) == R.SCOUT


def peut_voir_recrutement(user):
    return est_direction(user) or _role(user) in (R.ENTRAINEUR, R.SCOUT)


# Règles utilisables dans les templates : {% load acces %} {% if user|peut:"seances" %}
REGLES_MENU = {
    "joueurs": lambda u: getattr(u, "is_authenticated", False),
    "liste_entraineurs": peut_voir_liste_entraineurs,
    "entraineurs": peut_voir_entraineurs,
    "seances": peut_voir_seances,
    "planifier_seances": peut_planifier_seances,
    "scouting": peut_voir_scouting,
    "recrutement": peut_voir_recrutement,
    "dashboard": a_acces_dashboard,
}
