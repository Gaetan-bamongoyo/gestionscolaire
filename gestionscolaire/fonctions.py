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


DEVISE_DEFAUT = 'CDF'


def devise_ecole(ecole):
    """Devise active de l'établissement."""
    if not ecole:
        return DEVISE_DEFAUT
    from scolaireapp.models import Devise
    active = Devise.objects.filter(ecole=ecole, is_active=True).first()
    return active.devise if active else DEVISE_DEFAUT


def enregistrer_devise_ecole(ecole, code):
    """Enregistre ou active la devise de l'établissement."""
    from scolaireapp.models import Devise
    code = (code or '').strip().upper()
    if not code:
        raise ValueError('La devise est requise.')
    Devise.objects.filter(ecole=ecole).update(is_active=False)
    devise, _ = Devise.objects.update_or_create(
        ecole=ecole,
        devise=code,
        defaults={'is_active': True},
    )
    return devise


def parametre_recouvrement(ecole, section):
    """Paramètres de recouvrement pour l'établissement et la section."""
    defaults = {'montant_recouvre': 0, 'delai_regroupement': 30}
    if not ecole or not section:
        return defaults
    from finance.models import ParametreRecouvrement
    param = ParametreRecouvrement.objects.filter(
        ecole=ecole, section=section, is_active=True
    ).first()
    if not param:
        return defaults
    return {
        'montant_recouvre': param.montant_recouvre,
        'delai_regroupement': param.delai_regroupement,
        'objet': param,
    }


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
