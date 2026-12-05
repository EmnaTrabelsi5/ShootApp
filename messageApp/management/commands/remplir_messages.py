"""Données de démo de la messagerie : python manage.py remplir_messages [--reinitialiser]

Crée des discussions réalistes entre les comptes existants (admin, président, entraîneur,
staff, scout, joueurs), dont un groupe « Staff technique ». Sans --reinitialiser, la commande
ne recrée pas une discussion qui existe déjà (elle peut être relancée sans doublon).
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from messageApp.models import Conversation, Message, ParticipantConversation, Reaction
from messageApp.services import conversation_privee_entre

# (identifiant e-mail, minutes avant maintenant, texte, réponse à l'index n de la discussion, réactions {email: emoji})
DISCUSSIONS = [
    {
        "membres": ["admin@yalla.tn", "president1@yalla.tn"],
        "lu_par_tous": False,
        "messages": [
            ("president1@yalla.tn", 60 * 26, "Bonsoir, tu peux vérifier les accès des nouveaux scouts ? Kais n'arrive pas à se connecter."),
            ("admin@yalla.tn", 60 * 26 - 12, "Bonsoir Hédi, je regarde ça tout de suite."),
            ("admin@yalla.tn", 60 * 25, "C'est réglé : son compte était désactivé. Il peut se connecter avec scout.nord.", None, {"president1@yalla.tn": "👍"}),
            ("president1@yalla.tn", 60 * 3, "Merci ! Autre chose : on peut avoir le bilan des séances de la semaine pour la réunion de jeudi ?"),
            ("admin@yalla.tn", 60 * 2 + 40, "Oui, je l'exporte depuis le module Séances et je te l'envoie demain matin."),
            ("president1@yalla.tn", 9, "Parfait. Et pense à ajouter les absences des joueurs blessés.", 4),
        ],
    },
    {
        "membres": ["president1@yalla.tn", "entraineur1@yalla.tn"],
        "lu_par_tous": True,
        "messages": [
            ("entraineur1@yalla.tn", 60 * 30, "Président, la liste des 20 pour samedi est prête. Je vous l'envoie ?"),
            ("president1@yalla.tn", 60 * 29, "Oui vas-y. Amine Dridi est rétabli ?"),
            ("entraineur1@yalla.tn", 60 * 29 - 5, "Il a repris l'entraînement collectif mardi, il sera sur le banc."),
            ("entraineur1@yalla.tn", 60 * 29 - 4, "On démarre en 4-3-3, avec un bloc médian. Objectif : les 3 points 💪", None, {"president1@yalla.tn": "🔥"}),
            ("president1@yalla.tn", 60 * 5, "Bravo pour la victoire 2-0 ! Le vestiaire a très bien répondu."),
            ("entraineur1@yalla.tn", 60 * 4 + 50, "Merci ! Le pressing haut a vraiment payé en deuxième mi-temps.", 4, {"president1@yalla.tn": "❤️"}),
        ],
    },
    {
        "nom": "Staff technique",
        "membres": ["entraineur1@yalla.tn", "staff1@yalla.tn", "president1@yalla.tn", "admin@yalla.tn", "entraineur@devai.tn"],
        "lu_par_tous": False,
        "messages": [
            ("entraineur1@yalla.tn", 60 * 20, "Bonjour à tous 👋 Ce groupe sert à préparer les séances et le suivi médical de la semaine."),
            ("staff1@yalla.tn", 60 * 20 - 8, "Top. Point médical : 2 joueurs en soins (ischios), retour prévu jeudi."),
            ("entraineur@devai.tn", 60 * 19, "Je propose de baisser la charge mercredi : séance tactique + vidéo plutôt que du physique."),
            ("entraineur1@yalla.tn", 60 * 19 - 3, "D'accord avec Nabil. Je planifie ça dans le module Séances.", 2, {"entraineur@devai.tn": "👍", "staff1@yalla.tn": "👍"}),
            ("president1@yalla.tn", 60 * 2, "Pensez à me remonter les besoins en matériel avant vendredi (plots, ballons, GPS)."),
            ("staff1@yalla.tn", 70, "Il nous manque 10 ballons taille 5 et des chasubles jaunes."),
            ("entraineur1@yalla.tn", 22, "Rappel : séance demain 9h30, terrain B. Échauffement à 9h15 ⚽", None, {"staff1@yalla.tn": "🔥", "president1@yalla.tn": "👍"}),
        ],
    },
    {
        "membres": ["scout1@yalla.tn", "president1@yalla.tn"],
        "lu_par_tous": False,
        "messages": [
            ("scout1@yalla.tn", 60 * 48, "Bonjour président, j'ai vu un milieu très intéressant au tournoi U19 de Sousse."),
            ("president1@yalla.tn", 60 * 47, "Intéressant. Tu as un rapport ?"),
            ("scout1@yalla.tn", 60 * 46, "Oui, il est dans l'onglet Scouts. Note 8/10 : gros volume de jeu, bon pied gauche."),
            ("scout1@yalla.tn", 35, "Je retourne le voir dimanche contre l'ES Sahel, je vous fais un retour."),
        ],
    },
    {
        "membres": ["entraineur1@yalla.tn", "joueur1@yalla.tn"],
        "lu_par_tous": True,
        "messages": [
            ("joueur1@yalla.tn", 60 * 6, "Coach, je ressens encore une petite gêne au mollet. Je fais quoi demain ?"),
            ("entraineur1@yalla.tn", 60 * 5 + 50, "Passe voir Ines au staff médical avant la séance. On adaptera ton programme."),
            ("joueur1@yalla.tn", 60 * 5 + 45, "Ça marche, merci coach 🙏", None, {"entraineur1@yalla.tn": "👍"}),
        ],
    },
    {
        "membres": ["admin@yalla.tn", "staff1@yalla.tn"],
        "lu_par_tous": True,
        "messages": [
            ("staff1@yalla.tn", 60 * 72, "Salut, l'export PDF des fiches joueurs ne fonctionne pas chez moi."),
            ("admin@yalla.tn", 60 * 71, "Tu utilises quel navigateur ? Essaie avec Chrome et dis-moi."),
            ("staff1@yalla.tn", 60 * 70, "Avec Chrome ça marche 👍 Merci !"),
        ],
    },
]


class Command(BaseCommand):
    help = "Crée des discussions de démonstration pour la messagerie du club."

    def add_arguments(self, parser):
        parser.add_argument("--reinitialiser", action="store_true", help="Supprime d'abord toutes les conversations.")

    @transaction.atomic
    def handle(self, *args, **opts):
        U = get_user_model()
        if opts["reinitialiser"]:
            n = Conversation.objects.count()
            Conversation.objects.all().delete()
            self.stdout.write(f"{n} conversation(s) supprimée(s).")
        maintenant = timezone.now()
        creees = ignorees = 0
        for disc in DISCUSSIONS:
            users = {u.email: u for u in U.objects.filter(email__in=disc["membres"], is_active=True)}
            manquants = [e for e in disc["membres"] if e not in users]
            if manquants:
                self.stdout.write(self.style.WARNING(f"Discussion ignorée, comptes absents : {', '.join(manquants)}"))
                ignorees += 1
                continue
            membres = [users[e] for e in disc["membres"]]
            nom = disc.get("nom", "")
            if nom:
                existe = Conversation.objects.filter(est_groupe=True, nom=nom).exists()
            else:
                existe = conversation_privee_entre(membres[0], membres[1]) is not None
            if existe:
                ignorees += 1
                continue

            debut = maintenant - timedelta(minutes=disc["messages"][0][1] + 5)
            conv = Conversation.objects.create(
                est_groupe=bool(nom), nom=nom, cree_par=membres[0], cree_le=debut, dernier_message_le=debut
            )
            parts = {
                u.email: ParticipantConversation.objects.create(conversation=conv, utilisateur=u, rejoint_le=debut)
                for u in membres
            }
            crees = []
            for ligne in disc["messages"]:
                email, minutes, texte = ligne[:3]
                reponse = ligne[3] if len(ligne) > 3 else None
                reactions = ligne[4] if len(ligne) > 4 else {}
                quand = maintenant - timedelta(minutes=minutes)
                m = Message.objects.create(
                    conversation=conv, auteur=users[email], texte=texte, cree_le=quand, modifie_le=quand,
                    reponse_a=crees[reponse] if reponse is not None else None,
                )
                for qui, emoji in reactions.items():
                    if qui in users:
                        Reaction.objects.create(message=m, utilisateur=users[qui], emoji=emoji, cree_le=quand)
                crees.append(m)
                # L'auteur a lu jusqu'à son message
                parts[email].derniere_lecture = quand
            dernier = crees[-1]
            conv.dernier_message_le = dernier.cree_le
            conv.save(update_fields=["dernier_message_le"])
            for email, p in parts.items():
                if disc["lu_par_tous"]:
                    p.derniere_lecture = dernier.cree_le
                p.save()
            creees += 1
            self.stdout.write(f"  + {conv.nom or ' / '.join(u.prenom for u in membres)} ({len(crees)} messages)")

        self.stdout.write(self.style.SUCCESS(f"Messagerie : {creees} discussion(s) créée(s), {ignorees} ignorée(s)."))
