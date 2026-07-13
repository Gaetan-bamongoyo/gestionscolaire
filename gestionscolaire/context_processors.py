from gestionscolaire.fonctions import devise_ecole


def devise_context(request):
    ecole = getattr(request.user, 'ecole', None) if request.user.is_authenticated else None
    return {'devise': devise_ecole(ecole)}
