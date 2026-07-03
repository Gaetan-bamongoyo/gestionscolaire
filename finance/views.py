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
        "pourcentage": pourcentage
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
        if request.user.is_authenticated:
            if request.method == 'POST':
                data = request.POST
                get_id = data.get('id_frais')
                get_frais = data.get('frais_montant')
                get_classe = data.get('frais_classe')
                get_type = data.get('frais_type')
                get_is_obligatoire = data.get('is_obligatoire')
                
                # Gestion de la classe optionnelle (peut être vide pour "Toutes les classes")
                get_classe_by_id = None
                if get_classe:
                    get_classe_by_id = Classes.objects.get(id=get_classe, ecole=ecole, section=section)
                

                # recuperer l'ecole, la section et l'annee
                ecole = request.user.ecole
                section = request.user.section
                annee = annee_active(ecole)
                if not annee:
                    return JsonResponse({"success": False, "message": "Aucune année scolaire active."})
                
                # verifier si l'id existe (mode modification)
                if get_id:
                    get_frais_by_id = Frais.objects.get(id=get_id, ecole=ecole)
                    get_frais_by_id.frais = get_frais
                    get_frais_by_id.is_obligatoire = get_is_obligatoire
                    get_frais_by_id.type_frais = get_type
                    get_frais_by_id.classe = get_classe_by_id
                    get_frais_by_id.save()

                    return JsonResponse({"success":True, "message": "Modifier avec succes"})
                else:
                    # verifier si le frais existe deja pour cette classe et annee
                    if Frais.objects.filter(classe = get_classe_by_id, section = section, ecole = ecole, annee = annee, type_frais = get_type).exists():
                        return JsonResponse({"success":False, "message": "le frais existe deja"})
                    
                    Frais.objects.create(
                        classe = get_classe_by_id,
                        frais = get_frais,
                        annee = annee,
                        section = section,
                        ecole = ecole,
                        type_frais = get_type,
                        is_obligatoire = get_is_obligatoire
                    )
                    return JsonResponse({"success":True, "message": "enregistrer avec succes"})
        return JsonResponse({"success":False, "message": "Requête invalide"})
    except Exception:
        logger.exception("Erreur create_frais")
        return JsonResponse({"success": False, "message": "Erreur lors de l'enregistrement des frais."})

@login_required
def create_repartition_frais(request):
    try:
        if request.user.is_authenticated:
            if request.method == 'POST':
                data = request.POST
                get_id = data.get('id_repartition')
                get_motif = data.get('repartition_motif')
                get_montant = data.get('repartition_montant')
                get_frais = data.get('repartition_frais')
                
                if not get_frais:
                    return JsonResponse({"success": False, "message": "Veuillez sélectionner un frais principal."})
                    
                get_frais_id = Frais.objects.get(id=get_frais, ecole=ecole)

                # recuperer l'ecole, la section et l'annee
                ecole = request.user.ecole
                section = request.user.section
                annee = annee_active(ecole)
                if not annee:
                    return JsonResponse({"success": False, "message": "Aucune année scolaire active."})

                # verifier si l'id existe
                if get_id:
                    get_id_rep = RepartitionFrais.objects.get(id=get_id, ecole=ecole, section=section)
                    get_id_rep.motif = get_motif
                    get_id_rep.frais = get_frais_id
                    get_id_rep.montant = get_montant
                    get_id_rep.save()

                    # return redirect(reverse('setting') + '#repartition')
                    return JsonResponse({"success":True, "message":"Modifier avec succes"})
                
                # verifier si le repartition existe
                if RepartitionFrais.objects.filter(motif = get_motif, frais = get_frais_id, section = section, ecole = ecole, annee = annee).exists():
                    return JsonResponse({"success":False, "message": "Motif et frais deja enregistrer"})

                RepartitionFrais.objects.create(
                    motif = get_motif,
                    frais = get_frais_id,
                    section = section,
                    montant = get_montant,
                    ecole = ecole,
                    annee = annee
                )
                # return redirect(reverse('setting') + '#repartition')
                return JsonResponse({"success":True, "message":"enregistrer avec succes"})
        return JsonResponse({"success":False, "message": "Requête invalide"})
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
    annee = annee_active(ecole)
    if not annee:
        return JsonResponse([], safe=False)

    eleves = _filtrer_eleves_par_recherche(
        _eleves_inscrits_queryset(ecole, section, annee),
        query,
    )[:10]

    data = []
    for eleve in eleves:
        active_ins = Inscriptions.objects.filter(
            eleve=eleve,
            annee=annee,
        ).select_related('classe').first()
        classe_name = active_ins.classe.classe if active_ins and active_ins.classe else "N/A"
        reste, _ = _reste_a_payer_eleve(eleve, ecole, section, annee)
        photo_url = eleve.photo.url if eleve.photo else None
        data.append({
            'id': str(eleve.id),
            'nom': eleve.nom,
            'prenom': eleve.prenom,
            'postnom': eleve.postnom or '',
            'sexe': eleve.sexe,
            'matricule': eleve.matricule or '',
            'classe': classe_name,
            'photo_url': photo_url,
            'reste': reste if reste is not None else 0,
        })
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
            montant=montant,
            annee=get_repartition_obj.annee,
            ecole=ecole,
            section=section,
            user=request.user,
            reference=transaction_ref
        )

        return redirect(reverse('scolaire:profil_eleve', args=[eleve_id.id]) + '#finance')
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
    classe_id = request.GET.get("classe", "all")
    periode = request.GET.get("periode", "year")
    ecole = request.user.ecole
    section = request.user.section
    annee = annee_active(ecole)
    if not annee:
        return JsonResponse({"rows": [], "periode_label": _libelle_periode(periode)}, safe=False)

    date_debut, date_fin = _plage_dates_periode(periode)
    filtre_calendaire = date_debut is not None and date_fin is not None

    inscriptions = Inscriptions.objects.filter(
        annee=annee,
        classe__section=section,
        classe__ecole=ecole,
    ).select_related("eleve", "classe")

    if classe_id and classe_id != "all":
        inscriptions = inscriptions.filter(classe_id=classe_id)

    data = []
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

        data.append({
            "eleve": f"{ins.eleve.nom} {ins.eleve.postnom or ''} {ins.eleve.prenom}".strip(),
            "classe": str(ins.classe.classe) if ins.classe else "N/A",
            "total_frais": total_frais,
            "total_paye": total_paye,
            "reste": reste,
        })

    data.sort(key=lambda x: (x["classe"], x["eleve"]))
    return JsonResponse({
        "rows": data,
        "periode_label": _libelle_periode(periode),
        "filtre_calendaire": filtre_calendaire,
    }, safe=False)
