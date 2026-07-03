"""Utilitaires partagés du projet gestionscolaire."""

from django.http import JsonResponse
from django.shortcuts import redirect

ROLE_SUPER_ADMIN = 'super-admin'
ROLE_ADMIN = 'admin'
ROLE_COMPTABLE = 'comptable'
ROLE_ENSEIGNANT = 'enseignant'
ROLE_PROMOTEUR = 'promoteur'

_ROLE_ALIASES = {
    'super_admin': ROLE_SUPER_ADMIN,
}


def normalize_role(role):
    if not role:
        return role
    return _ROLE_ALIASES.get(role, role)


def annee_active(ecole):
    if not ecole:
        return None
    from scolaireapp.models import AnneeScolaires
    return AnneeScolaires.objects.filter(ecole=ecole, is_active=True).first()


def eleve_belongs_ecole(eleve, ecole):
    if not ecole or not eleve:
        return False
    if eleve.ecole_id:
        return eleve.ecole_id == ecole.id
    from scolaireapp.models import Inscriptions
    return Inscriptions.objects.filter(eleve=eleve, classe__ecole=ecole).exists()


def get_eleve_for_user(user, eleve_id):
    from scolaireapp.models import Eleves
    try:
        eleve = Eleves.objects.get(id=eleve_id)
    except Eleves.DoesNotExist:
        return None
    if not user.ecole_id:
        return None
    if not eleve_belongs_ecole(eleve, user.ecole):
        return None
    return eleve


def section_belongs_ecole(section, ecole):
    return section and ecole and section.ecole_id == ecole.id


def paiement_belongs_user(paiement, user):
    if not paiement or not user.ecole_id:
        return False
    if paiement.ecole_id != user.ecole_id:
        return False
    if user.section_id and paiement.section_id and paiement.section_id != user.section_id:
        return False
    return True


def redirect_after_login(user):
    role = normalize_role(user.role)
    if role == ROLE_COMPTABLE:
        return redirect('finance:comptabilite')
    return redirect('dashboard')


def json_error(message, status=400):
    return JsonResponse({'success': False, 'message': message}, status=status)


def repartitions_frais_classe(classe, ecole, section, annee):
    """Tranches de frais applicables à une classe (y compris frais globaux)."""
    from django.db.models import Q
    from finance.models import RepartitionFrais

    if not classe or not ecole or not section or not annee:
        return RepartitionFrais.objects.none()
    return RepartitionFrais.objects.filter(
        ecole=ecole,
        section=section,
        annee=annee,
    ).filter(
        Q(frais__classe=classe) | Q(frais__classe__isnull=True)
    )
