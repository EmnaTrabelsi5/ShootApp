"""Badge des messages non lus dans le menu (templates/base.html)."""


def messagerie(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    try:
        from .services import nb_conversations_non_lues

        return {"nb_messages_non_lus": nb_conversations_non_lues(user)}
    except Exception:  # table absente avant migrate
        return {"nb_messages_non_lus": 0}
