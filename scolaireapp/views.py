import logging
from django.db import IntegrityError
from django.urls import reverse
from django.shortcuts import render, redirect
from django.http import JsonResponse, HttpResponse
from django.db.models import Sum
from datetime import date
from .models import *
from user.models import *
from finance.models import *
from django.contrib.auth.decorators import login_required
from finance.models import Frais, Paiement
from gestionscolaire.fonctions import annee_active, get_eleve_for_user, repartitions_frais_classe, devise_ecole, enregistrer_devise_ecole, parametre_recouvrement
from .attestation_pdf import build_attestation_pdf

logger = logging.getLogger(__name__)

# Create your views here.

@login_required
def regenereMatricule(request):
    if request.user.is_authenticated:
        ecole = request.user.ecole
        get_ecole = Ecole.objects.get(id = ecole.id)
        dernier = Eleves.objects.filter(ecole = get_ecole).order_by('-id').first()
        
        numero = 1
        if dernier and dernier.matricule:
            matricule_net = dernier.matricule[1:]
            numero = int(matricule_net) + 1
        else:
            numero = 1
        return f"{get_ecole.nom.upper()[0]}{str(numero).zfill(6)}"
 
@login_required
def rechercheParent(request):
    telephone = request.GET.get('telephone_parent')
    if not telephone:
        return JsonResponse({'exists': False})
    
    parent = Parents.objects.filter(telephone=telephone).first()
    if parent:
        data = {
            'exists': True,
            'id': parent.id,
            'nom': parent.nom,
            'prenom': parent.prenom,
            'profession': parent.profession,
            'telephone': parent.telephone,
            'email': parent.email,
            'adresse': parent.adresse
        }
    else:
        data = {'exists': False}
    return JsonResponse(data)

@login_required
def rechercheEleve(request):
    nom = request.GET.get('nom_eleve')
    postnom = request.GET.get('postnom_eleve')
    prenom = request.GET.get('prenom_eleve')
    class_id = request.GET.get('classe')
    annee_id = request.GET.get('annee')
    
    # Récupérer l'année scolaire (soit par ID, soit l'active de l'école)
    if annee_id:
        annee_scolaire = AnneeScolaires.objects.filter(id=annee_id).first()
    else:
        annee_scolaire = annee_active(request.user.ecole)

    if not (nom and postnom and prenom and annee_scolaire):
        return JsonResponse({'exists': False})

    eleve = Eleves.objects.filter(nom=nom, postnom=postnom, prenom=prenom).first()
    if eleve:
        # Vérifier s'il y a une inscription pour cet élève, cette classe et cette année
        query = Inscriptions.objects.filter(eleve=eleve, annee=annee_scolaire)
        if class_id:
            query = query.filter(classe_id=class_id)
        
        inscription = query.first()
        if inscription:
            data_eleve = { 
                'exists': True, 
                'id': eleve.id, 
                'nom': eleve.nom, 
                'postnom': eleve.postnom, 
                'prenom': eleve.prenom, 
                'classe': inscription.classe.classe, 
                'annee': inscription.annee.annee, 
            } 
        else:
            data_eleve = {'exists': False}
    else:
        data_eleve = {'exists': False}
    return JsonResponse(data_eleve)

@login_required
def create_or_return_parent_id(request):
    if request.method == 'POST':
        id = request.POST.get('id_parent')
        if id:
            try:
                parent = Parents.objects.get(id=id)
                return parent.id
            except Parents.DoesNotExist:
                pass
        else:
            nom = request.POST.get('nom_parent')
            prenom = request.POST.get('prenom_parent')
            profession = request.POST.get('profession_parent')
            email = request.POST.get('email_parent')
            adresse = request.POST.get('adresse_parent')
            telephone = request.POST.get('telephone_parent')

            parent, created = Parents.objects.get_or_create(
                nom=nom,
                prenom=prenom,
                profession=profession,
                email=email,
                adresse=adresse,
                telephone=telephone
            )
            return parent.id

@login_required
def inscriptionPage(request):
    if request.user.is_authenticated:
        ecole = request.user.ecole
        section = request.user.section
        get_annee = AnneeScolaires.objects.filter(is_active=True, ecole=ecole) 

        # Afficher les classes en fonction de la section de l'école
        get_classe = Classes.objects.filter(section = section, section__ecole = ecole, is_active=True)

        get_option = Options.objects.filter(ecole=ecole, is_active=True)

        data = {
            'annee': get_annee,
            'classe': get_classe,
            'option': get_option,
            'section': section
        }
        return render(request, 'eleves/eleve.html', data)

@login_required
def enregistreInscription(request):
    if request.user.is_authenticated:
        if request.method == 'POST':
            data = request.POST

            # recuperer ou creer le parent et recuperer son id
            get_parent_id = create_or_return_parent_id(request)
            parent = Parents.objects.get(id=get_parent_id)
            parent.id

            # recuperer la section de l'ecole pour verifier si c'est secondaire ou pas
            ecole = request.user.ecole
            section = request.user.section
            matricule = regenereMatricule(request)

            # recuperer les informations de l'eleve
            get_nomeleve = data.get('nom_enfant')
            get_postnomeleve = data.get('postnom_enfant')
            get_prenomeleve = data.get('prenom_enfant')
            get_sexe = data.get('sexe')
            get_lieunaissance = data.get('lieu_enfant')
            get_datenaissance = data.get('date_enfant')
            get_telephoneeleve = data.get('telephone_enfant')
            get_adresseeleve = data.get('adresse_enfant')
            get_photo = request.FILES.get('photo')
            
            # creer l'eleve
            get_eleve = Eleves.objects.create(
                matricule = matricule,
                nom = get_nomeleve,
                postnom = get_postnomeleve,
                prenom = get_prenomeleve,
                sexe = get_sexe,
                lieunaissance = get_lieunaissance,
                datenaissance = get_datenaissance,
                telephone = get_telephoneeleve,
                adresse = get_adresseeleve,
                photo = get_photo,
                parent = parent,
                ecole = ecole
            )
            get_eleve.id

            # recuperer les informations de l'inscription
            get_classe = data.get('classe')
            get_classe_id = Classes.objects.get(id=get_classe, ecole=ecole, section=section)
            get_annee = annee_active(ecole)
            if not get_annee:
                return redirect('scolaire:inscription')

            
            # verifier si l'eleve est deja inscrit pour eviter les doublons
            if Inscriptions.objects.filter(eleve = get_eleve.id, annee = get_annee).exists():
                return redirect('scolaire:inscription')
            
            try:
                Inscriptions.objects.create(
                    classe = get_classe_id,
                    eleve = get_eleve,
                    annee = get_annee,
                )
            except IntegrityError:
                return redirect('scolaire:inscription')
            return redirect('scolaire:classe')
            
        else:
            return redirect('scolaire:inscription')

@login_required
def settingPage(request):
    if request.user.is_authenticated:
        # recuperer la section enregistrer deja
        section_possible = [
            "Primaire","Secondaire","Maternelle"
        ]
        sections_enregistrees = Section.objects.filter(ecole=request.user.ecole).values_list('section', flat=True)
        sections_disponible = [
            section for section in section_possible if section not in sections_enregistrees
        ]

        # recuperer les roles enregistrer deja
        role_disponible = [
            "enseignant","comptable"
        ]

        # recuperer les sections de l'ecole
        get_sections = Section.objects.filter(ecole = request.user.ecole)
        
        # recuperer les utilisateurs
        get_users = Utilisateurs.objects.filter(ecole = request.user.ecole)
        get_classe = Classes.objects.filter(section = request.user.section, is_active=True)
        get_annee = AnneeScolaires.objects.filter(ecole = request.user.ecole)
        # 
        annee_actuelle = annee_active(request.user.ecole)
        # recuperer les informations de l'ecole
        get_ecole = request.user.ecole

        get_frais = Frais.objects.filter(ecole = get_ecole, section = request.user.section, annee = annee_actuelle).order_by('classe__classe')
        get_frais_obligatoire = Frais.objects.filter(ecole = get_ecole, section = request.user.section, is_obligatoire=True, annee = annee_actuelle, type_frais='Scolarite').order_by('classe__classe')
        get_repartition = RepartitionFrais.objects.filter(ecole = get_ecole, section = request.user.section, annee = annee_actuelle).order_by('frais__classe__classe')
        get_options = Options.objects.filter(ecole = get_ecole) 
        recouvrement_cfg = parametre_recouvrement(get_ecole, request.user.section)

        context = {
            'section':sections_disponible,
            'users':get_users,
            'classes':get_classe,
            'annee': get_annee,
            'ecole': get_ecole,
            'roles': role_disponible,
            'sections': get_sections,
            'list_frais': get_frais,
            'repartition_frais':get_repartition,
            'options': get_options,
            'liste_section':get_sections,
            'frais_obligatoire': get_frais_obligatoire,
            'devise_actuelle': devise_ecole(get_ecole),
            'recouvrement_montant': recouvrement_cfg['montant_recouvre'],
            'recouvrement_delai': recouvrement_cfg['delai_regroupement'],
        }
        return render(request, 'setting.html', context)

@login_required
def saveClasse(request):
    if request.user.is_authenticated:
        if request.method == 'POST':
            data = request.POST
            get_classe = data.get('classe_nom')
            get_id = data.get('id_classe')
            get_is_active = True if data.get('is_active') == 'on' else False
            get_option = data.get('option_classe')

            # recuperer l'id de l'option (optionnel)
            get_option_id = None
            if get_option:
                try:
                    get_option_id = Options.objects.get(id = get_option)
                except (Options.DoesNotExist, ValueError):
                    pass

            # recuperer la section de l'ecole pour verifier si c'est secondaire ou pas
            section = request.user.section

            # recuperer l'ecole de l'utilisateur pour l'associer a la classe
            ecole = request.user.ecole

            # verification si l'id existe pour mise à jour
            if get_id and get_id != '':
                try:
                    get_classe_id = Classes.objects.get(id = get_id, ecole = ecole)
                    get_classe_id.classe = get_classe
                    get_classe_id.is_active = get_is_active
                    get_classe_id.option = get_option_id
                    get_classe_id.save()
                    return JsonResponse({
                        'success': True,
                        'message': 'Classe mise à jour avec succès.'
                    })
                except (Classes.DoesNotExist, ValueError):
                    pass # Si l'ID est invalide, on continue comme une nouvelle création ou on renvoie une erreur
            
            # Vérification d'existence pour une nouvelle classe ou si la mise à jour a échoué
            if Classes.objects.filter(classe = get_classe, section = section, ecole = ecole, option = get_option_id).exists():
                return JsonResponse({
                    'success': False,
                    'message': 'La classe existe deja.'
                })

            else:
                Classes.objects.create(
                    classe = get_classe,
                    section = section,
                    ecole = ecole,
                    is_active = get_is_active,
                    option = get_option_id
                )
                return JsonResponse({
                    'success': True,
                    'message': 'Classe enregistrée avec succès.'
                })

@login_required
def create_annee(request):
    if request.user.is_authenticated:
        if request.method == 'POST':
            data = request.POST
            get_id = data.get('id_annee')
            get_annee = data.get('annee_nom')

            # recuperer l'ecole de l'utilisateur pour l'associer a l'annee academique
            ecole = request.user.ecole

            if AnneeScolaires.objects.filter(annee = get_annee, ecole = ecole).exists():
                return JsonResponse({
                    'success': False,
                    'message': 'L\'annee scolaire existe deja.'
                })

            if get_id:
                AnneeScolaires.objects.filter(ecole=ecole).update(is_active=False)

                get_annee_id = AnneeScolaires.objects.get(id = get_id, ecole = ecole)
                get_annee_id.annee = get_annee
                get_annee_id.is_active = True
                get_annee_id.save()
                return JsonResponse({
                    'success': True,
                    'message': 'Annee scolaire mise à jour avec succès.'
                }) 
            
            else:
                # Désactiver les années académiques existantes pour cette école
                AnneeScolaires.objects.filter(ecole=ecole).update(is_active=False)

                # Créer la nouvelle année académique et l'associer à l'école

                AnneeScolaires.objects.create(
                    annee = get_annee,
                    ecole = ecole)
                return JsonResponse({
                    'success': True,
                    'message': 'Annee scolaire mise à jour avec succès.'
                }) 

@login_required
def create_option(request):
    if request.user.is_authenticated:
        if request.method == 'POST':
            data = request.POST
            get_id = data.get('id_option')
            get_option = data.get('option_nom')
            # Les checkboxes renvoient 'on' si cochées, sinon elles ne sont pas dans le POST
            get_is_active = True if data.get('is_active') == 'on' else False

            # recuperer l'ecole de l'utilisateur pour l'associer a l'option
            ecole = request.user.ecole

            if get_id:
                # En cas de modification, on vérifie si un AUTRE enregistrement porte le même nom
                if Options.objects.filter(option = get_option, ecole = ecole).exclude(id = get_id).exists():
                    return JsonResponse({
                        'success': False,
                        'message': 'Une autre option avec ce nom existe deja.'
                    })

                get_option_id = Options.objects.get(id = get_id, ecole = ecole)
                get_option_id.option = get_option
                get_option_id.is_active = get_is_active
                get_option_id.save()
                return JsonResponse({
                    'success': True,
                    'message': 'Option mise à jour avec succès.'
                }) 
            
            else:
                if Options.objects.filter(option = get_option, ecole = ecole).exists():
                    return JsonResponse({
                        'success': False,
                        'message': 'L\'option existe deja.'
                    })

                # Créer la nouvelle option et l'associer à l'école
                Options.objects.create(
                    option = get_option,
                    ecole = ecole,
                    is_active = get_is_active
                )
                return JsonResponse({
                    'success': True,
                    'message': 'Option enregistrée avec succès.'
                }) 

@login_required
def classePage(request):
    if request.user.is_authenticated:
        section = request.user.section
        ecole = request.user.ecole
        get_classe = Classes.objects.filter(section = section, section__ecole = ecole, is_active=True)
        annee = AnneeScolaires.objects.filter(is_active = True, ecole = ecole).first()
        print(get_classe)
        
        # Si c'est une requête AJAX pour récupérer les données d'une classe
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            classe_id = request.GET.get('id')
            if classe_id:
                try:
                    # Récupérer la classe par ID pour éviter les doublons de nom
                    classe_obj = Classes.objects.get(id=classe_id, section=section)
                    
                    # Récupérer les inscriptions de cette classe
                    inscriptions = Inscriptions.objects.filter(classe=classe_obj, is_active=True, classe__section__ecole = ecole, annee = annee)
                    print(inscriptions)
                    
                    # Préparer les données des élèves
                    eleves_data = []
                    total_filles = 0
                    total_garcons = 0
                    
                    for inscription in inscriptions:
                        eleve = inscription.eleve
                        
                        # Calculer les initiales
                        initials = f"{eleve.nom[0]}{eleve.prenom[0]}"
                        
                        # Compter filles/garçons
                        if eleve.sexe.lower() in ['f', 'femme', 'féminin', 'fille']:
                            total_filles += 1
                        else:
                            total_garcons += 1
                        
                        # Formater la date de naissance
                        date_naissance = eleve.datenaissance.strftime('%d.%m.%Y') if eleve.datenaissance else '-'
                        
                        # Calculer l'âge
                        age = '-'
                        if eleve.datenaissance:
                            today = date.today()
                            age = today.year - eleve.datenaissance.year - ((today.month, today.day) < (eleve.datenaissance.month, eleve.datenaissance.day))
                        
                        eleves_data.append({
                            'initials': initials,
                            'id': eleve.id,
                            'matricule': eleve.matricule,
                            'nom_complet': f"{eleve.nom} {eleve.postnom} {eleve.prenom}",
                            'sexe': eleve.sexe,
                            'age': age,
                            'date_naissance': date_naissance,
                            'lieu_naissance': eleve.lieunaissance,
                            'telephone': eleve.telephone,
                            'adresse': eleve.adresse,
                            'option': inscription.classe.option.option if (inscription.classe and inscription.classe.option) else '-',
                            'parent': f"{eleve.parent.nom} {eleve.parent.prenom}"
                        })
                    
                    # Calculer les statistiques
                    total_eleves = len(eleves_data)
                    
                    # Retourner les données en JSON
                    data = {
                        'total': total_eleves,
                        'girls': total_filles,
                        'boys': total_garcons,
                        'students': eleves_data
                    }
                    
                    return JsonResponse(data)
                    
                except Classes.DoesNotExist:
                    return JsonResponse({'error': 'Classe non trouvée'}, status=404)
                except Exception:
                    logger.exception("Erreur chargement élèves par classe")
                    return JsonResponse({'error': 'Une erreur est survenue.'}, status=500)
        
        return render(request, 'classe.html', {'get_classe':get_classe})

@login_required
def modifierPage(request, id):
    eleve = get_eleve_for_user(request.user, id)
    if not eleve:
        return redirect('scolaire:classe')
    return render(request, 'eleves/modifier.html', {'eleve': eleve})

@login_required
def modifierEleve(request):
    if request.user.is_authenticated:
        if request.method == "POST":
            data = request.POST

            # recuperer les informations de parent et enregistrement
            id = data.get('id_parent')
            nom = data.get('nom_parent')
            prenom = data.get('prenom_parent')
            profession = data.get('profession_parent')
            email = data.get('email_parent')
            adresse = data.get('adresse_parent')
            telephone = data.get('telephone_parent')

            parent = Parents.objects.get(id = id)
            Parents.objects.filter(id = id).update(
                nom=nom,
                prenom=prenom,
                profession=profession,
                email=email,
                adresse=adresse,
                telephone=telephone
            )

            
            # recuperer les informations de l'eleve et enregistrement
            get_id_eleve = data.get('id_eleve')
            get_nomeleve = data.get('nom_enfant')
            get_postnomeleve = data.get('postnom_enfant')
            get_prenomeleve = data.get('prenom_enfant')
            get_sexe = data.get('sexe')
            get_lieunaissance = data.get('lieu_enfant')
            get_datenaissance = data.get('date_enfant')
            get_telephoneeleve = data.get('telephone_enfant')
            get_adresseeleve = data.get('adresse_enfant')
            get_photo = request.FILES.get('photo')

            eleve = get_eleve_for_user(request.user, get_id_eleve)
            if not eleve:
                return redirect('scolaire:classe')
            
            # Eleves.objects.filter(id = get_id_eleve,).update(
            eleve.nom = get_nomeleve
            eleve.postnom = get_postnomeleve
            eleve.prenom = get_prenomeleve
            eleve.sexe = get_sexe
            eleve.lieunaissance = get_lieunaissance
            eleve.datenaissance = get_datenaissance
            eleve.telephone = get_telephoneeleve
            eleve.adresse = get_adresseeleve
            if get_photo:
                eleve.photo = get_photo
            eleve.parent = parent
            eleve.save()
            # )
            print(get_datenaissance)
            return redirect('scolaire:classe')

@login_required
def profilEleve(request, id):
    try:

        # informations utilisateur
        ecole = request.user.ecole
        section = request.user.section

        # récupération élève
        eleve = get_eleve_for_user(request.user, id)
        if not eleve:
            return redirect('scolaire:classe')

        # année sélectionnée
        annee_id = request.GET.get("annee")

        if annee_id:
            annee = AnneeScolaires.objects.get(id=annee_id, ecole=ecole)
        else:
            annee = annee_active(ecole)

        # toutes les années pour le select
        annees = AnneeScolaires.objects.filter(ecole=ecole ).order_by('-annee')

        # inscription actuelle
        inscription_actuelle = Inscriptions.objects.filter(eleve=eleve).select_related(
            'classe','annee','classe__ecole').order_by('-dateinscription').first()

        # inscription selon année choisie
        inscription_annee = Inscriptions.objects.filter(
            eleve=eleve, annee=annee).select_related('classe','annee' ).first()

        # historique des inscriptions
        inscriptions_all = Inscriptions.objects.filter(
            eleve=eleve,
            classe__ecole=ecole,
            classe__section=section,
        ).select_related(
            'classe', 'classe__option', 'annee'
        ).order_by('-annee__annee', '-dateinscription')

        # classes disponibles
        classe = Classes.objects.filter(
            section=section,
            section__ecole=ecole,
            is_active=True
        )

        # réinscription
        reinscription = 1

        if inscription_actuelle and (
            (annee and annee == inscription_actuelle.annee) or inscription_annee is not None
        ):
            reinscription = 0

        # calcul âge
        age = 0

        if eleve.datenaissance:
            today = date.today()
            age = (today.year - eleve.datenaissance.year - ((today.month,today.day) < (eleve.datenaissance.month,eleve.datenaissance.day)))

        # situation financière
        situations_financieres = []

        total_paye = 0
        total_prevu = 0

        # récupérer répartitions
        if inscription_annee:
            repartitions = repartitions_frais_classe(
                inscription_annee.classe, ecole, section, annee
            ).select_related('frais')
        else:
            repartitions = []

        # boucle frais
        for rep in repartitions:
            paiements = Paiement.objects.filter(
                eleve=eleve,
                frais=rep,
                annee=annee
            )
            montant_paye = paiements.aggregate(
                total=Sum('montant')
            )['total'] or 0
            montant_prevu = rep.montant
            reste = montant_prevu - montant_paye
            total_paye += montant_paye
            total_prevu += montant_prevu

            # statut
            if reste <= 0:
                statut = 'Soldé'
            elif montant_paye > 0:
                statut = 'Partiellement payé'
            else:
                statut = 'Non payé'

            situations_financieres.append({
                'id': rep.id,
                'motif': rep.motif,
                'montant_prevu': montant_prevu,
                'montant_paye': montant_paye,
                'reste': reste,
                'statut': statut,
                'date': (paiements.last().date if paiements.exists() else None)
            })

        # dette totale
        dette_totale = total_prevu - total_paye
        context = {
            'eleve': eleve,
            'inscription': inscription_annee,
            'inscriptions_all': inscriptions_all,
            'situations': situations_financieres,
            'total_paye': total_paye,
            'total_prevu': total_prevu,
            'dette_totale': dette_totale,
            'age': age,
            'today': date.today(),
            'reinscription': reinscription,
            'annee_active': annee,
            'annees': annees,
            'classe': classe
        }
        
        return render(
            request,
            'eleves/profil.html',
            context
        )
    except Eleves.DoesNotExist:
        return redirect('scolaire:classe')

@login_required
def uploadPhoto(request, id):
    eleve = get_eleve_for_user(request.user, id)
    if not eleve:
        return redirect('scolaire:classe')
    if request.method == 'POST':
        photo = request.FILES.get('photo')
        if photo:
            eleve.photo = photo
            eleve.save()
    return redirect(reverse('scolaire:profil_eleve', args=[id]))

@login_required
def reinscrireEleve(request, id):
    if request.method == 'POST':
        try:
            eleve = get_eleve_for_user(request.user, id)
            if not eleve:
                return JsonResponse({'success': False, 'message': 'Accès refusé.'}, status=403)
            annee = annee_active(request.user.ecole)
            if not annee:
                return JsonResponse({'success': False, 'message': 'Aucune année scolaire active.'})
            classe_id = request.POST.get('classe')
            classe = Classes.objects.get(id=classe_id, ecole=request.user.ecole, section=request.user.section)
            
            # Vérifier si l'élève est déjà inscrit pour cette année
            if Inscriptions.objects.filter(eleve=eleve, annee=annee).exists():
                return JsonResponse({'success': False, 'message': 'L\'élève est déjà inscrit pour cette année.'})
            
            # Créer une nouvelle inscription
            Inscriptions.objects.create(
                eleve=eleve,
                classe=classe,
                annee=annee
            )
            return redirect(reverse('scolaire:profil_eleve', args=[id]))
        except Eleves.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'Élève non trouvé.'})
    else:
        return JsonResponse({'success': False, 'message': 'Requête invalide.'})


@login_required
def attestation_scolarite(request, id):
    eleve = get_eleve_for_user(request.user, id)
    if not eleve:
        return redirect('scolaire:classe')

    ecole = request.user.ecole
    section = request.user.section
    annee = annee_active(ecole)
    if not annee:
        return HttpResponse(
            "Aucune année scolaire active. Veuillez activer une année dans les paramètres.",
            status=400,
            content_type='text/plain; charset=utf-8',
        )

    inscription = Inscriptions.objects.filter(
        eleve=eleve,
        annee=annee,
        classe__ecole=ecole,
        classe__section=section,
    ).select_related('classe', 'classe__option', 'annee').first()

    if not inscription:
        return HttpResponse(
            "Cet élève n'est pas inscrit pour l'année scolaire en cours.",
            status=400,
            content_type='text/plain; charset=utf-8',
        )

    signataire = request.user.get_full_name().strip()
    pdf_buffer = build_attestation_pdf(
        eleve, ecole, section, annee, inscription, signataire=signataire
    )

    matricule = eleve.matricule or str(eleve.id)[:8]
    filename = f"attestation_{matricule}.pdf"
    response = HttpResponse(pdf_buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    return response


@login_required
def carte_eleve(request, id):
    eleve = get_eleve_for_user(request.user, id)
    if not eleve:
        return redirect('scolaire:classe')

    ecole = request.user.ecole
    section = request.user.section
    annee = annee_active(ecole)

    inscription = None
    if annee:
        inscription = Inscriptions.objects.filter(
            eleve=eleve,
            annee=annee,
            classe__ecole=ecole,
            classe__section=section,
        ).select_related('classe', 'classe__option').first()

    matricule_qr = eleve.matricule or str(eleve.id)[:8].upper()

    context = {
        'eleve': eleve,
        'ecole': ecole,
        'section': section,
        'annee': annee,
        'inscription': inscription,
        'matricule_qr': matricule_qr,
    }
    return render(request, 'eleves/carte.html', context)

@login_required
def create_devise(request):
    if request.method != 'POST':
        return redirect('scolaire:setting')

    code = request.POST.get('devise', '').strip().upper()
    if not code:
        return redirect(reverse('scolaire:setting') + '#ecole')

    ecole = request.user.ecole
    if not ecole:
        return redirect('scolaire:setting')

    enregistrer_devise_ecole(ecole, code)
    return redirect(reverse('scolaire:setting') + '#ecole')
