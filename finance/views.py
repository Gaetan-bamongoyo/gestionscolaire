from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from scolaireapp.models import *
from .models import *
from django.urls import reverse
from django.db.models import Sum, Q
from django.http import JsonResponse
from datetime import datetime, timedelta
from django.utils import timezone
import logging
import uuid
from gestionscolaire.fonctions import (
    annee_active,
    get_eleve_for_user,
    paiement_belongs_user,
    repartitions_frais_classe,
    devise_ecole,
    parametre_recouvrement,
)

logger = logging.getLogger(__name__)

# Create your views here.

def get_finance_stats(ecole, section):
    # Montant cumulé des paiements du jour
    from django.utils import timezone
    montant_du_jour = Paiement.objects.filter(
        ecole=ecole,
        section=section,
        date__date=timezone.now().date()
    ).aggregate(Sum("montant"))["montant__sum"] or 0

    # Pourcentage global de recouvrement
    total_frais = RepartitionFrais.objects.filter(ecole=ecole, section=section).aggregate(Sum("montant"))["montant__sum"] or 0
    total_paye = Paiement.objects.filter(ecole=ecole, section=section).aggregate(Sum("montant"))["montant__sum"] or 0
    
    pourcentage = 0
    if total_frais and total_frais > 0:
        pourcentage = int((total_paye / total_frais) * 100)
        
    return {
        "montant_du_jour": montant_du_jour,
        "pourcentage": pourcentage,
        "devise": devise_ecole(ecole),
    }


def _eleves_inscrits_queryset(ecole, section, annee):
    """Élèves inscrits pour l'année active dans la section de l'utilisateur."""
    if not annee:
        return Eleves.objects.none()
    return Eleves.objects.filter(
        inscriptions__annee=annee,
        inscriptions__classe__section=section,
        inscriptions__classe__ecole=ecole,
    ).distinct()


def _eleves_inscrits_tous_queryset(ecole, section):
    """Élèves ayant au moins une inscription dans la section (toutes années)."""
    return Eleves.objects.filter(
        inscriptions__classe__section=section,
        inscriptions__classe__ecole=ecole,
    ).distinct()


def _inscription_eleve(eleve, ecole, section, annee=None):
    """Dernière inscription de l'élève (optionnellement pour une année donnée)."""
    qs = Inscriptions.objects.filter(
        eleve=eleve,
        classe__section=section,
        classe__ecole=ecole,
    ).select_related('classe', 'classe__option', 'annee')
    if annee:
        qs = qs.filter(annee=annee)
    return qs.order_by('-dateinscription', '-annee__annee').first()


def _filtrer_eleves_par_recherche(queryset, query):
    """Filtre par nom, prénom, postnom ou matricule (supporte « nom prénom »)."""
    terms = [t for t in query.split() if t]
    if not terms:
        return queryset.none()
    for term in terms:
        queryset = queryset.filter(
            Q(matricule__icontains=term)
            | Q(nom__icontains=term)
            | Q(prenom__icontains=term)
            | Q(postnom__icontains=term)
        )
    return queryset


def _situation_financiere_eleve(eleve, ecole, section, annee, periode_debut=None, periode_fin=None):
    """
    Situation financière pour l'année scolaire : frais applicables à la classe
    de l'élève et paiements rattachés à ces tranches uniquement.
    """
    inscription = Inscriptions.objects.filter(eleve=eleve, annee=annee).first()
    if not inscription:
        return None

    repartitions = repartitions_frais_classe(
        inscription.classe, ecole, section, annee
    )
    if not repartitions.exists():
        return {
            'total_prevu': 0,
            'total_paye_annee': 0,
            'total_paye_periode': 0,
            'reste': 0,
            'sans_frais': True,
        }

    total_prevu = 0
    reste = 0
    total_paye_periode = 0
    filtre_calendaire = periode_debut is not None and periode_fin is not None

    for rep in repartitions:
        base_qs = Paiement.objects.filter(
            eleve=eleve,
            frais=rep,
            annee=annee,
            ecole=ecole,
            section=section,
        )
        paye_tranche = base_qs.aggregate(Sum('montant'))['montant__sum'] or 0
        total_prevu += rep.montant
        reste += max(0, rep.montant - paye_tranche)

        if filtre_calendaire:
            paye_periode = base_qs.filter(
                date__date__gte=periode_debut,
                date__date__lte=periode_fin,
            ).aggregate(Sum('montant'))['montant__sum'] or 0
            total_paye_periode += paye_periode

    total_paye_annee = total_prevu - reste
    if not filtre_calendaire:
        total_paye_periode = total_paye_annee

    return {
        'total_prevu': total_prevu,
        'total_paye_annee': total_paye_annee,
        'total_paye_periode': total_paye_periode,
        'reste': reste,
        'sans_frais': False,
    }


def _situations_profil_eleve(eleve, ecole, section, annee):
    """Lignes du tableau situation financière (profil élève)."""
    inscription = Inscriptions.objects.filter(eleve=eleve, annee=annee).first()
    if not inscription:
        return {
            'situations': [],
            'total_paye': 0,
            'total_prevu': 0,
            'dette_totale': 0,
        }

    repartitions = repartitions_frais_classe(
        inscription.classe, ecole, section, annee
    ).select_related('frais')

    situations = []
    total_paye = 0
    total_prevu = 0

    for rep in repartitions:
        paiements = Paiement.objects.filter(eleve=eleve, frais=rep, annee=annee)
        montant_paye = paiements.aggregate(total=Sum('montant'))['total'] or 0
        montant_prevu = rep.montant
        reste = montant_prevu - montant_paye
        total_paye += montant_paye
        total_prevu += montant_prevu

        if reste <= 0:
            statut = 'Soldé'
        elif montant_paye > 0:
            statut = 'Partiellement payé'
        else:
            statut = 'Non payé'

        dernier = paiements.order_by('date').last()
        situations.append({
            'id': str(rep.id),
            'motif': rep.motif,
            'montant_prevu': montant_prevu,
            'montant_paye': montant_paye,
            'reste': reste,
            'statut': statut,
            'date': dernier.date.strftime('%d/%m/%Y') if dernier else '',
        })

    return {
        'situations': situations,
        'total_paye': total_paye,
        'total_prevu': total_prevu,
        'dette_totale': total_prevu - total_paye,
    }


def _reste_a_payer_eleve(eleve, ecole, section, annee):
    """Calcule le reste total à payer (somme des tranches non soldées)."""
    situation = _situation_financiere_eleve(eleve, ecole, section, annee)
    if situation is None:
        return None, "L'élève n'est pas inscrit pour l'année en cours."
    if situation['sans_frais']:
        return None, "Aucun frais n'est configuré pour cette classe."
    return situation['reste'], None


def _total_frais_classe(classe, ecole, section, annee):
    return repartitions_frais_classe(classe, ecole, section, annee).aggregate(
        Sum('montant')
    )['montant__sum'] or 0


def _plage_dates_periode(periode):
    """Retourne (debut, fin) pour filtrer les paiements par date calendaire."""
    today = timezone.localdate()
    if periode == 'today':
        return today, today
    if periode == 'week':
        debut = today - timedelta(days=today.weekday())
        return debut, today
    if periode == 'month':
        return today.replace(day=1), today
    return None, None


def _libelle_periode(periode):
    labels = {
        'today': "Aujourd'hui",
        'week': 'Cette semaine',
        'month': 'Ce mois',
        'year': 'Année scolaire',
    }
    return labels.get(periode, 'Année scolaire')


def _donnees_rapport_financier(ecole, section, classe_id='all', periode='year'):
    """Lignes et totaux du bilan financier selon classe et période."""
    annee = annee_active(ecole)
    if not annee:
        return {
            'rows': [],
            'periode_label': _libelle_periode(periode),
            'filtre_calendaire': False,
            'annee': None,
            'classe_label': 'Toutes les classes',
            'totaux': {'total_frais': 0, 'total_paye': 0, 'reste': 0},
        }

    date_debut, date_fin = _plage_dates_periode(periode)
    filtre_calendaire = date_debut is not None and date_fin is not None

    inscriptions = Inscriptions.objects.filter(
        annee=annee,
        classe__section=section,
        classe__ecole=ecole,
    ).select_related('eleve', 'classe')

    classe_label = 'Toutes les classes'
    if classe_id and classe_id != 'all':
        inscriptions = inscriptions.filter(classe_id=classe_id)
        classe_obj = Classes.objects.filter(id=classe_id, ecole=ecole, section=section).first()
        if classe_obj:
            classe_label = classe_obj.classe

    rows = []
    sum_frais = sum_paye = sum_reste = 0
    for ins in inscriptions:
        situation = _situation_financiere_eleve(
            ins.eleve,
            ecole,
            section,
            annee,
            date_debut if filtre_calendaire else None,
            date_fin if filtre_calendaire else None,
        )
        if situation is None:
            continue

        total_frais = situation['total_prevu']
        total_paye = (
            situation['total_paye_periode']
            if filtre_calendaire
            else situation['total_paye_annee']
        )
        reste = situation['reste']

        if filtre_calendaire and total_paye == 0:
            continue

        rows.append({
            'eleve': f"{ins.eleve.nom} {ins.eleve.postnom or ''} {ins.eleve.prenom}".strip(),
            'classe': str(ins.classe.classe) if ins.classe else 'N/A',
            'total_frais': total_frais,
            'total_paye': total_paye,
            'reste': reste,
        })
        sum_frais += total_frais
        sum_paye += total_paye
        sum_reste += reste

    rows.sort(key=lambda x: (x['classe'], x['eleve']))
    return {
        'rows': rows,
        'periode_label': _libelle_periode(periode),
        'filtre_calendaire': filtre_calendaire,
        'annee': annee,
        'classe_label': classe_label,
        'totaux': {
            'total_frais': sum_frais,
            'total_paye': sum_paye,
            'reste': sum_reste,
        },
    }


# une fonction qui verifier si le montant que l'utilisateur saisie est inferieur au montant total
@login_required
def recherche_frais_repartition(request):
    frais_id = request.GET.get('frais')
    if not frais_id:
        return JsonResponse({'exists': False})
        
    try:
        get_frais = Frais.objects.get(id=frais_id, ecole=request.user.ecole)
        annee = annee_active(request.user.ecole)
        if not annee:
            return JsonResponse({'exists': False})

        total = RepartitionFrais.objects.filter(
            frais=get_frais,
            ecole=request.user.ecole,
            annee=annee,
        ).aggregate(Sum("montant"))["montant__sum"] or 0

        reste = get_frais.frais - total

        data = {
            'exists': True,
            'total': total,
            'reste': reste,
            'frais_global': get_frais.frais
        }
    except (Frais.DoesNotExist, ValueError):
        data = {'exists': False}
    return JsonResponse(data)

# la fonction qui verifier le montant que l'eleve doit payer par rapport a une tranche
@login_required
def recherche_montant_tranche(request):
    frais_id = request.GET.get('frais')
    get_eleve = request.GET.get('eleve')
    if not frais_id:
        return JsonResponse({'exists': False})  
    if not get_eleve:
        return JsonResponse({'exists': False})
        
    try:
        if not get_eleve_for_user(request.user, get_eleve):
            return JsonResponse({'exists': False})
        get_frais_paye = Paiement.objects.filter(
            frais=frais_id, eleve=get_eleve, ecole=request.user.ecole
        ).aggregate(Sum("montant"))["montant__sum"] or 0
        
        get_frais_total = RepartitionFrais.objects.get(
            id=frais_id, ecole=request.user.ecole
        ).montant

        reste = get_frais_total - get_frais_paye

        data = {
            'exists': True,
            'total': get_frais_paye,
            'reste': reste
        }
    except (Paiement.DoesNotExist, ValueError):
        data = {'exists': False}
    return JsonResponse(data)

    
@login_required
def create_frais(request):
    try:
        if not request.user.is_authenticated or request.method != 'POST':
            return JsonResponse({"success": False, "message": "Requête invalide"})

        data = request.POST
        ecole = request.user.ecole
        section = request.user.section
        annee = annee_active(ecole)
        if not annee:
            return JsonResponse({"success": False, "message": "Aucune année scolaire active."})

        get_id = data.get('id_frais') or None
        get_frais_raw = data.get('frais_montant')
        get_classe = data.get('frais_classe')
        get_type = data.get('frais_type')
        get_is_obligatoire = data.get('is_obligatoire') in ('1', 'on', 'true', 'True')

        if not get_frais_raw:
            return JsonResponse({"success": False, "message": "Le montant est obligatoire."})
        if not get_type:
            return JsonResponse({"success": False, "message": "Veuillez sélectionner un type de frais."})

        try:
            montant_frais = int(float(get_frais_raw))
        except (TypeError, ValueError):
            return JsonResponse({"success": False, "message": "Montant invalide."})

        get_classe_by_id = None
        if get_classe:
            get_classe_by_id = Classes.objects.get(
                id=get_classe, ecole=ecole, section=section
            )

        if get_id:
            get_frais_by_id = Frais.objects.get(id=get_id, ecole=ecole)
            get_frais_by_id.frais = montant_frais
            get_frais_by_id.is_obligatoire = get_is_obligatoire
            get_frais_by_id.type_frais = get_type
            get_frais_by_id.classe = get_classe_by_id
            get_frais_by_id.save()
            return JsonResponse({"success": True, "message": "Modifier avec succes"})

        if Frais.objects.filter(
            classe=get_classe_by_id,
            section=section,
            ecole=ecole,
            annee=annee,
            type_frais=get_type,
        ).exists():
            return JsonResponse({"success": False, "message": "le frais existe deja"})

        Frais.objects.create(
            classe=get_classe_by_id,
            frais=montant_frais,
            annee=annee,
            section=section,
            ecole=ecole,
            type_frais=get_type,
            is_obligatoire=get_is_obligatoire,
        )
        return JsonResponse({"success": True, "message": "enregistrer avec succes"})
    except Classes.DoesNotExist:
        return JsonResponse({"success": False, "message": "Classe invalide."}, status=400)
    except Frais.DoesNotExist:
        return JsonResponse({"success": False, "message": "Frais introuvable."}, status=404)
    except Exception:
        logger.exception("Erreur create_frais")
        return JsonResponse({"success": False, "message": "Erreur lors de l'enregistrement des frais."})

@login_required
def create_repartition_frais(request):
    try:
        if not request.user.is_authenticated or request.method != 'POST':
            return JsonResponse({"success": False, "message": "Requête invalide"})

        data = request.POST
        ecole = request.user.ecole
        section = request.user.section
        annee = annee_active(ecole)
        if not annee:
            return JsonResponse({"success": False, "message": "Aucune année scolaire active."})

        get_id = data.get('id_repartition') or None
        get_motif = data.get('repartition_motif')
        get_montant_raw = data.get('repartition_montant')
        get_frais = data.get('repartition_frais')

        if not get_frais:
            return JsonResponse({"success": False, "message": "Veuillez sélectionner un frais principal."})
        if not get_motif:
            return JsonResponse({"success": False, "message": "Le motif est obligatoire."})
        if not get_montant_raw:
            return JsonResponse({"success": False, "message": "Le montant est obligatoire."})

        try:
            montant = int(float(get_montant_raw))
        except (TypeError, ValueError):
            return JsonResponse({"success": False, "message": "Montant invalide."})

        get_frais_id = Frais.objects.get(id=get_frais, ecole=ecole)

        if get_id:
            get_id_rep = RepartitionFrais.objects.get(id=get_id, ecole=ecole, section=section)
            get_id_rep.motif = get_motif
            get_id_rep.frais = get_frais_id
            get_id_rep.montant = montant
            get_id_rep.save()
            return JsonResponse({"success": True, "message": "Modifier avec succes"})

        if RepartitionFrais.objects.filter(
            motif=get_motif,
            frais=get_frais_id,
            section=section,
            ecole=ecole,
            annee=annee,
        ).exists():
            return JsonResponse({"success": False, "message": "Motif et frais deja enregistrer"})

        RepartitionFrais.objects.create(
            motif=get_motif,
            frais=get_frais_id,
            section=section,
            montant=montant,
            ecole=ecole,
            annee=annee,
        )
        return JsonResponse({"success": True, "message": "enregistrer avec succes"})
    except Frais.DoesNotExist:
        return JsonResponse({"success": False, "message": "Frais principal introuvable."}, status=404)
    except RepartitionFrais.DoesNotExist:
        return JsonResponse({"success": False, "message": "Répartition introuvable."}, status=404)
    except Exception:
        logger.exception("Erreur create_repartition_frais")
        return JsonResponse({"success": False, "message": "Erreur lors de la répartition."})

@login_required
def comptabilitePage(request):
    if request.user.is_authenticated:
        ecole = request.user.ecole
        section = request.user.section
        eleves = Inscriptions.objects.filter(classe__section__ecole=ecole)
        annee = annee_active(ecole)
        if not annee:
            return render(request, 'comptabilite/comptabilite.html', {
                'eleves': [], 'paiements': [], 'classes': [],
                'montant_du_jour': 0, 'pourcentage': 0,
            })

        # recuperer les paiements
        paiements = Paiement.objects.filter(ecole=ecole, section=section, annee=annee)
        # recuperer les classes pour le filtre
        classes = Classes.objects.filter(ecole=ecole, section=section)
        stats = get_finance_stats(ecole, section)
        context = {
            'eleves': eleves,
            'paiements': paiements,
            'classes': classes,
            'montant_du_jour': stats['montant_du_jour'],
            'pourcentage': stats['pourcentage'],
        }

        return render(request, 'comptabilite/comptabilite.html', context)

# recherche un eleve
@login_required
def recherche_eleve(request):
    query = request.GET.get("q", "").strip()
    if not query or len(query) < 2:
        return JsonResponse([], safe=False)

    ecole = request.user.ecole
    section = request.user.section
    scope = request.GET.get("scope", "annee")
    annee = annee_active(ecole)

    if scope == "inscrits":
        base_qs = _eleves_inscrits_tous_queryset(ecole, section)
    else:
        if not annee:
            return JsonResponse([], safe=False)
        base_qs = _eleves_inscrits_queryset(ecole, section, annee)

    eleves = _filtrer_eleves_par_recherche(base_qs, query)[:10]

    data = []
    for eleve in eleves:
        if scope == "inscrits":
            inscription = _inscription_eleve(eleve, ecole, section)
        else:
            inscription = _inscription_eleve(eleve, ecole, section, annee)

        classe_name = "N/A"
        annee_label = ""
        if inscription and inscription.classe:
            classe_name = inscription.classe.classe
            if inscription.classe.option:
                classe_name += f" / {inscription.classe.option.option}"
            if scope == "inscrits" and inscription.annee:
                annee_label = inscription.annee.annee

        reste = None
        if scope != "inscrits" and annee:
            reste, _ = _reste_a_payer_eleve(eleve, ecole, section, annee)

        photo_url = eleve.photo.url if eleve.photo else None
        item = {
            'id': str(eleve.id),
            'nom': eleve.nom,
            'prenom': eleve.prenom,
            'postnom': eleve.postnom or '',
            'sexe': eleve.sexe,
            'matricule': eleve.matricule or '',
            'classe': classe_name,
            'photo_url': photo_url,
        }
        if annee_label:
            item['annee'] = annee_label
        if reste is not None:
            item['reste'] = reste
        data.append(item)
    return JsonResponse(data, safe=False)


# recherche le frais pour la classe par rapport a l'eleve
@login_required
def recherche_frais_classe(request):
    get_eleve = request.GET.get("eleve_id")
    if not get_eleve:
        return JsonResponse({"exists": False, "message": "Aucun élève spécifié"})

    ecole = request.user.ecole
    section = request.user.section
    annee = annee_active(ecole)
    if not annee:
        return JsonResponse({"exists": False, "message": "Aucune année scolaire active."})

    try:
        eleve = get_eleve_for_user(request.user, get_eleve)
        if not eleve:
            return JsonResponse({"exists": False, "message": "Élève introuvable ou accès refusé."})
    except ValueError:
        return JsonResponse({"exists": False, "message": "Élève introuvable."})

    montant, erreur = _reste_a_payer_eleve(eleve, ecole, section, annee)
    if erreur:
        return JsonResponse({"exists": False, "message": erreur})

    inscription = Inscriptions.objects.filter(eleve=eleve, annee=annee).select_related('classe').first()
    classe_nom = inscription.classe.classe if inscription and inscription.classe else ''

    return JsonResponse({
        'exists': True,
        'montant': montant,
        'classe': classe_nom,
    })

# enregistrement de paiement de frais scolaire
@login_required
def create_paiement(request):
    try:
        if not request.user.is_authenticated:
            return JsonResponse({"success": False, "message": "Utilisateur non authentifié"})

        # recuperer les donnees
        data = request.POST
        get_id = data.get('eleve_id')
        get_montant = data.get('frais_montant')

        eleve_id = get_eleve_for_user(request.user, get_id)
        if not eleve_id:
            return JsonResponse({"success": False, "message": "Élève introuvable ou accès refusé."})
        
        if not get_montant:
            return JsonResponse({"success": False, "message": "Identifiant élève ou montant manquant."})

        # convertir le montant en float
        montant = float(get_montant)
        utilisateur = request.user
        ecole = request.user.ecole
        section = request.user.section
        annee = annee_active(ecole)
        if not annee:
            return JsonResponse({"success": False, "message": "Aucune année scolaire active."})

        # recuperer l'inscription
        inscription = Inscriptions.objects.filter(eleve=eleve_id, annee=annee).first()
        if not inscription:
            return JsonResponse({"success": False, "message": "Inscription introuvable"})

        # recuperer les repartitions (classe + frais globaux)
        repartitions = repartitions_frais_classe(
            inscription.classe, ecole, section, annee
        )

        # recuperer les paiements par rapport a un eleve
        paiements = Paiement.objects.filter(
            eleve=eleve_id,
            annee=annee,
            ecole=ecole,
            section=section
        )

        # Calcul du déjà payé
        frais_deja_paye = {}
        for p in paiements:
            if p.frais:
                rid = p.frais.id
                frais_deja_paye[rid] = frais_deja_paye.get(rid, 0) + p.montant

        # Generer une reference unique pour toute la transaction
        transaction_ref = f"REC-{uuid.uuid4().hex[:8].upper()}"
        
        # Répartition intelligente
        paiement_cree = False
        for rep in repartitions:
            rid = rep.id
            total_frais = rep.montant
            deja = frais_deja_paye.get(rid, 0)

            reste = total_frais - deja

            if reste <= 0:
                continue
            if montant <= 0:
                break

            if montant >= reste:
                montant_utilise = reste
            else:
                montant_utilise = montant

            Paiement.objects.create(
                eleve = eleve_id,
                frais = rep,
                montant = montant_utilise,
                annee = annee,
                ecole = ecole,
                section = section,
                user = utilisateur,
                reference = transaction_ref
            )
            montant -= montant_utilise
            paiement_cree = True

        if not paiement_cree:
            return JsonResponse({"success": False, "message": "Aucun paiement enregistré (Le solde de l'élève est peut-être déjà à 0)."})

        # Collecter les infos pour l'update AJAX
        nouveaux = []
        liste_creee = Paiement.objects.filter(reference=transaction_ref)
        for p in liste_creee:
            nouveaux.append({
                "id": str(p.id),
                "reference": p.reference,
                "eleve_nom": f"{p.eleve.nom} {p.eleve.postnom} {p.eleve.prenom}",
                "montant": p.montant,
                "date": p.date.strftime("%d/%m/%Y"),
                "motif": p.frais.motif if p.frais else "N/A",
                "recu_url": reverse('finance:recu', args=[p.reference])
            })

        return JsonResponse({
            "success": True,
            "message": "Paiement enregistré avec succès",
            "new_payments": nouveaux,
            # "stats": get_finance_stats(ecole, section),
            "redirect": f"/finance/recu/{transaction_ref}/"
        })
    except Exception as e:
        logger.exception("Erreur create_paiement")
        return JsonResponse({
            "success": False,
            "message": "Une erreur est survenue lors de l'enregistrement du paiement.",
        })

@login_required
def create_paiement_profil_eleve(request, id):
    try:
        if request.method != 'POST':
            return JsonResponse({"success": False, "message": "Requête invalide"})

        eleve_id = get_eleve_for_user(request.user, id)
        if not eleve_id:
            return JsonResponse({"success": False, "message": "Élève introuvable ou accès refusé."}, status=403)

        get_montant = request.POST.get('montant')
        if not get_montant:
            return JsonResponse({"success": False, "message": "Montant manquant."})
        montant = float(get_montant)

        get_repartition = request.POST.get('situation_id')
        ecole = request.user.ecole
        section = request.user.section
        get_repartition_obj = RepartitionFrais.objects.get(
            id=get_repartition, ecole=ecole, section=section
        )

        transaction_ref = f"REC-{uuid.uuid4().hex[:8].upper()}"

        Paiement.objects.create(
            eleve=eleve_id,
            frais=get_repartition_obj,
            montant=int(float(montant)),
            annee=get_repartition_obj.annee,
            ecole=ecole,
            section=section,
            user=request.user,
            reference=transaction_ref
        )

        recu_url = reverse('finance:recu', args=[transaction_ref])
        finance_data = _situations_profil_eleve(
            eleve_id, ecole, section, get_repartition_obj.annee
        )
        return JsonResponse({
            "success": True,
            "message": "Paiement enregistré avec succès",
            "redirect": recu_url,
            **finance_data,
        })
    except RepartitionFrais.DoesNotExist:
        return JsonResponse({"success": False, "message": "Tranche de frais introuvable."}, status=404)
    except Exception:
        logger.exception("Erreur create_paiement_profil_eleve")
        return JsonResponse({
            "success": False,
            "message": "Une erreur est survenue lors de l'enregistrement du paiement.",
        })

@login_required
def delete_paiement(request, id):
    try:
        if not request.user.is_authenticated:
            return JsonResponse({"success": False, "message": "Utilisateur non authentifié"})
        
        paiement = Paiement.objects.get(id=id)
        if not paiement_belongs_user(paiement, request.user):
            return JsonResponse({"success": False, "message": "Accès refusé."}, status=403)

        ecole = paiement.ecole
        section = paiement.section
        paiement.delete()
        
        return JsonResponse({
            "success": True, 
            "message": "Paiement supprimé avec succès",
            "stats": get_finance_stats(ecole, section)
        })
    except Paiement.DoesNotExist:
        return JsonResponse({"success": False, "message": "Paiement introuvable."}, status=404)
    except Exception:
        logger.exception("Erreur delete_paiement")
        return JsonResponse({
            "success": False,
            "message": "Une erreur est survenue lors de la suppression.",
        })

# recuperer le reçu de paiement
@login_required
def get_recu(request, id):
    try:
        if not request.user.is_authenticated:
            return JsonResponse({"success": False, "message": "Utilisateur non authentifié"})

        # recuperer les paiements par la reference de transaction
        liste_paiements = Paiement.objects.filter(reference=id)
        
        if not liste_paiements.exists():
             return JsonResponse({"success": False, "message": "Aucun paiement trouvé pour cette référence."})

        premier_p = liste_paiements.first()
        if premier_p.ecole_id != request.user.ecole_id:
            return JsonResponse({"success": False, "message": "Accès refusé."}, status=403)
             
        total = sum(p.montant for p in liste_paiements)
        mon_ecole = request.user.ecole
        eleve = premier_p.eleve
        
        # recuperer la classe (depuis le premier paiement)
        classe = premier_p.frais.frais.classe if premier_p.frais else None
        
        # URL de vérification (URL absolue)
        verif_url = request.build_absolute_uri(reverse('finance:verifier_paiement', args=[id]))
        
        context = {
            'paiements': liste_paiements,
            'total': total,
            'eleve': eleve,
            'ecole': mon_ecole,
            'classe': classe,
            'ref': id,
            'date': premier_p.date,
            'verif_url': verif_url
        }
        return render(request, 'comptabilite/recu.html', context)
    except Exception:
        logger.exception("Erreur get_recu")
        return JsonResponse({
            "success": False,
            "message": "Une erreur est survenue lors de la génération du reçu.",
        })

# Vue publique pour vérifier l'authenticité d'un reçu (pas de login requis)
def verifier_paiement(request, reference):
    try:
        # recuperer les paiements par la reference de transaction
        liste_paiements = Paiement.objects.filter(reference=reference)
        
        if not liste_paiements.exists():
             return render(request, 'comptabilite/verifier.html', {'exists': False})
             
        total = sum(p.montant for p in liste_paiements)
        premier_p = liste_paiements.first()
        eleve = premier_p.eleve
        ecole = premier_p.ecole
        
        context = {
            'exists': True,
            'paiements': liste_paiements,
            'total': total,
            'eleve': eleve,
            'ecole': ecole,
            'ref': reference,
            'date': premier_p.date
        }
        return render(request, 'comptabilite/verifier.html', context)
    except Exception:
        logger.exception("Erreur verifier_paiement")
        return render(request, 'comptabilite/verifier.html', {'exists': False})

@login_required
def ajax_rapports_financiers(request):
    classe_id = request.GET.get('classe', 'all')
    periode = request.GET.get('periode', 'year')
    rapport = _donnees_rapport_financier(
        request.user.ecole,
        request.user.section,
        classe_id,
        periode,
    )
    return JsonResponse({
        'rows': rapport['rows'],
        'periode_label': rapport['periode_label'],
        'filtre_calendaire': rapport['filtre_calendaire'],
    }, safe=False)


@login_required
def imprimer_rapport(request):
    classe_id = request.GET.get('classe', 'all')
    periode = request.GET.get('periode', 'year')
    rapport = _donnees_rapport_financier(
        request.user.ecole,
        request.user.section,
        classe_id,
        periode,
    )
    context = {
        'ecole': request.user.ecole,
        'section': request.user.section,
        'classe_label': rapport['classe_label'],
        'periode_label': rapport['periode_label'],
        'filtre_calendaire': rapport['filtre_calendaire'],
        'annee': rapport['annee'],
        'rows': rapport['rows'],
        'totaux': rapport['totaux'],
        'date_impression': timezone.localdate(),
    }
    return render(request, 'comptabilite/rapport_imprimer.html', context)


@login_required
def recouvrement_page(request):
    ecole = request.user.ecole
    section = request.user.section
    cfg = parametre_recouvrement(ecole, section)
    return render(request, 'comptabilite/recouvrement.html', {
        'ecole': ecole,
        'section': section,
        'annee': annee_active(ecole),
        'montant_seuil': cfg['montant_recouvre'],
        'delai_regroupement': cfg['delai_regroupement'],
    })


@login_required
def scanner_recouvrement(request):
    """Recherche un élève par matricule (QR carte) et renvoie son statut de recouvrement."""
    matricule = (request.GET.get('matricule') or '').strip()
    if not matricule:
        return JsonResponse({'success': False, 'message': 'Matricule requis.'})

    ecole = request.user.ecole
    section = request.user.section
    annee = annee_active(ecole)
    if not ecole or not section or not annee:
        return JsonResponse({
            'success': False,
            'message': "École, section ou année scolaire active manquante.",
        })

    eleve = Eleves.objects.filter(
        Q(ecole=ecole) | Q(inscriptions__classe__ecole=ecole),
        matricule__iexact=matricule,
    ).distinct().first()

    # Fallback carte sans matricule : 8 premiers caractères de l'UUID
    if not eleve and len(matricule) >= 8:
        prefix = matricule[:8].lower()
        for candidat in Eleves.objects.filter(
            Q(ecole=ecole) | Q(inscriptions__classe__ecole=ecole)
        ).distinct().only('id'):
            if str(candidat.id).lower().startswith(prefix):
                eleve = Eleves.objects.get(id=candidat.id)
                break

    if not eleve:
        return JsonResponse({
            'success': False,
            'message': "Aucun élève trouvé pour ce matricule.",
        })

    inscription = Inscriptions.objects.filter(
        eleve=eleve,
        annee=annee,
        classe__ecole=ecole,
        classe__section=section,
    ).select_related('classe', 'classe__option').first()

    if not inscription:
        return JsonResponse({
            'success': False,
            'message': "Cet élève n'est pas inscrit dans votre section pour l'année en cours.",
        })

    situation = _situation_financiere_eleve(eleve, ecole, section, annee)
    if situation is None:
        return JsonResponse({
            'success': False,
            'message': "Impossible de calculer la situation financière.",
        })

    cfg = parametre_recouvrement(ecole, section)
    seuil = cfg['montant_recouvre'] or 0
    reste = situation['reste']

    # Seuil 0 : en ordre seulement si entièrement soldé ; sinon reste < seuil
    if seuil <= 0:
        en_ordre = reste <= 0
    else:
        en_ordre = reste < seuil

    photo_url = ''
    if eleve.photo:
        try:
            photo_url = request.build_absolute_uri(eleve.photo.url)
        except ValueError:
            photo_url = ''

    nom = ' '.join(
        p for p in [eleve.nom, eleve.postnom or '', eleve.prenom] if p
    ).strip()
    classe_label = inscription.classe.classe
    if inscription.classe.option:
        classe_label = f"{classe_label} — {inscription.classe.option.option}"

    return JsonResponse({
        'success': True,
        'en_ordre': en_ordre,
        'message': (
            "L'élève est en ordre."
            if en_ordre
            else "L'élève n'est pas en ordre."
        ),
        'eleve': {
            'id': str(eleve.id),
            'nom': nom,
            'matricule': eleve.matricule or '',
            'sexe': eleve.sexe or '',
            'photo_url': photo_url,
            'classe': classe_label,
        },
        'finance': {
            'total_prevu': situation['total_prevu'],
            'total_paye': situation['total_paye_annee'],
            'reste': reste,
            'seuil': seuil,
            'devise': devise_ecole(ecole),
            'sans_frais': situation.get('sans_frais', False),
        },
        'profil_url': reverse('scolaire:profil_eleve', args=[eleve.id]),
    })


@login_required
def save_parametre_recouvrement(request):
    try:
        if request.method != 'POST':
            return JsonResponse({'success': False, 'message': 'Requête invalide.'})

        ecole = request.user.ecole
        section = request.user.section
        if not ecole or not section:
            return JsonResponse({'success': False, 'message': 'École ou section manquante.'})

        montant_raw = request.POST.get('montant_recouvre', '').strip()
        delai_raw = request.POST.get('delai_regroupement', '').strip()

        if montant_raw == '':
            return JsonResponse({'success': False, 'message': 'Le montant à recouvrer est obligatoire.'})
        if delai_raw == '':
            return JsonResponse({'success': False, 'message': 'Le délai de regroupement est obligatoire.'})

        try:
            montant_recouvre = int(float(montant_raw))
            delai_regroupement = int(delai_raw)
        except (TypeError, ValueError):
            return JsonResponse({'success': False, 'message': 'Valeurs numériques invalides.'})

        if montant_recouvre < 0:
            return JsonResponse({'success': False, 'message': 'Le montant ne peut pas être négatif.'})
        if delai_regroupement < 1:
            return JsonResponse({'success': False, 'message': 'Le délai doit être d\'au moins 1 jour.'})

        ParametreRecouvrement.objects.update_or_create(
            ecole=ecole,
            section=section,
            defaults={
                'montant_recouvre': montant_recouvre,
                'delai_regroupement': delai_regroupement,
                'is_active': True,
            },
        )
        return JsonResponse({
            'success': True,
            'message': 'Paramètres de recouvrement enregistrés.',
            'montant_recouvre': montant_recouvre,
            'delai_regroupement': delai_regroupement,
        })
    except Exception:
        logger.exception('Erreur save_parametre_recouvrement')
        return JsonResponse({
            'success': False,
            'message': 'Erreur lors de l\'enregistrement des paramètres.',
        })
