from django.shortcuts import render, redirect
from django.http import JsonResponse
from .models import *
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from scolaireapp.models import *
from gestionscolaire.fonctions import annee_active, redirect_after_login, section_belongs_ecole


def create_section(request, ecole):
    if request.method == 'POST':
        data = request.POST
        get_section = data.get('section')


        create_section = Section.objects.create(
            section = get_section,
            ecole_id = ecole
        )
        return create_section.id

def create_user(request):
    if request.method != 'POST':
        return redirect('create_compte')
    if Ecole.objects.exists() and not request.user.is_authenticated:
        messages.error(request, "La création d'école est réservée à la première installation.")
        return redirect('login')

    if request.method == 'POST':
        data = request.POST
        get_username = data.get('username')
        get_password = data.get('password')

        # recuperer ou creer une ecole et recuperer son id
        get_nomecole = data.get('nom_ecole')
        get_adresseecole = data.get('adresse_ecole')
        get_telephoneecole = data.get('telephone_ecole')
        get_emailecole = data.get('email_ecole')
        get_arreteministerielecole = data.get('arreteministeriel_ecole')
        get_datecreationecole = data.get('datecreation_ecole')
        get_province = data.get('province_ecole')
        get_ville = data.get('ville_ecole')

        create_ecole = Ecole.objects.create(
            nom = get_nomecole,
            adresse = get_adresseecole,
            telephone = get_telephoneecole,
            email = get_emailecole,
            arreteministeriel = get_arreteministerielecole,
            datecreation = get_datecreationecole,
            ville = get_ville,
            province = get_province
        )
        # create_ecole.id

        # recuperer ou creer la section et recuperer son id
        section = create_section(request, create_ecole.id)

        # creer le compte utilisateur et recuperer son id
        create_user = Utilisateurs.objects.create_user(
            username = get_username,
            password = get_password,
            role = "super-admin",
            email = get_emailecole,
            ecole_id = create_ecole.id,
            section_id = section
        )
        
        # l'utilisateur est automatiquement connecté après sa création
        login(request, create_user)
        return redirect('dashboard')

def loginUser(request):
    if request.method == 'POST':
        data = request.POST
        get_username = data.get('username')
        get_password = data.get('password')

        user = authenticate(request, username=get_username, password=get_password)

        if user is not None:
            login(request, user)
            return redirect_after_login(user)
        else:
            messages.error(request, "Nom d'utilisateur ou mot de passe incorrect.")
            return redirect('login')
    else:
        return redirect('login')

def logoutPage(request):
    logout(request)
    return redirect('login')

@login_required
def dashboardPage(request):
    if request.user.is_authenticated:
        section = request.user.section
        ecole = request.user.ecole
        annee = annee_active(ecole)
        
        # Calculer les statistiques réelles
        total_eleves = 0
        total_classes = 0
        total_options = 0
        if annee:
            total_eleves = Inscriptions.objects.filter(annee=annee, classe__section=section, classe__section__ecole=ecole).count()
            total_classes = Classes.objects.filter(section=section, ecole=ecole, is_active=True).count()
            total_options = Options.objects.filter(ecole=ecole, is_active=True).count()
            
        context = {
            'section': section,
            'annee': annee,
            'total_eleves': total_eleves,
            'total_classes': total_classes,
            'total_options': total_options
        }
        return render(request, 'dashboard.html', context)

def loginPage(request):
    return render(request, 'login.html')

def create_compte_page(request):
    return render(request, 'create_compte.html')

@login_required
def nouveau_utilisateur(request):
    if request.user.is_authenticated:

        # recuperation de l'ecole et section
        ecole = request.user.ecole
        section = request.user.section
        

        if request.method == 'POST':
            data = request.POST
            get_username = data.get('user_username')
            get_password = data.get('user_password')
            get_role = data.get('user_role')
            get_email = data.get('user_email')
            get_section_id = data.get('user_section')
            get_nom = data.get('user_nom')

            # Recuperer la section cible (celle choisie dans le formulaire)
            try:
                target_section = Section.objects.get(id=get_section_id, ecole=ecole)
            except (Section.DoesNotExist, ValueError):
                return JsonResponse({
                    'success': False,
                    'message': 'Section invalide.'
                })

            if not section_belongs_ecole(target_section, ecole):
                return JsonResponse({
                    'success': False,
                    'message': 'Cette section n\'appartient pas à votre école.'
                })

            get_id = data.get('id_utilisateur')
            get_is_active = True if data.get('is_active') == 'on' else False

            # verifier si l'utilisateur id existe et on modifier
            if get_id and Utilisateurs.objects.filter(id = get_id).exists():
                user_to_update = Utilisateurs.objects.get(id = get_id, ecole=ecole)
                
                # Vérifications d'unicité en excluant l'utilisateur actuel
                if Utilisateurs.objects.filter(username=get_username).exclude(id=get_id).exists():
                    return JsonResponse({'success': False, 'message': 'Ce nom d\'utilisateur est déjà pris.'})
                
                if Utilisateurs.objects.filter(email=get_email).exclude(id=get_id).exists():
                    return JsonResponse({'success': False, 'message': 'Cet email est déjà utilisé.'})

                user_to_update.username = get_username
                user_to_update.email = get_email
                user_to_update.role = get_role
                user_to_update.section = target_section
                user_to_update.first_name = get_nom
                user_to_update.is_active = get_is_active
                
                if get_password:
                    user_to_update.set_password(get_password)
                
                user_to_update.save()
                return JsonResponse({
                    'success': True,
                    'message': 'Utilisateur mis à jour avec succès.'
                })

            # verifier si l'utilisateur existe deja (Creation)
            if Utilisateurs.objects.filter(username = get_username).exists():
                return JsonResponse({
                    'success': False,
                    'message': 'Un utilisateur avec ce nom d\'utilisateur existe deja.'
                })
            
            # verifier si l'email existe deja (Creation)
            if Utilisateurs.objects.filter(email = get_email).exists():
                return JsonResponse({
                    'success': False,
                    'message': 'Un utilisateur avec ce email existe deja.'
                })
            
            # verifier si le role admin pour cette section existe déjà (Creation)
            if get_role == 'admin' and Utilisateurs.objects.filter(role = 'admin', section = target_section, ecole = ecole).exists():
                return JsonResponse({
                    'success': False,
                    'message': 'Un admin existe déjà pour cette section.'
                })

            if not get_password:
                return JsonResponse({
                    'success': False,
                    'message': 'Le mot de passe est obligatoire pour un nouvel utilisateur.'
                })

            # enregistrement de nouveau utilisateur
            Utilisateurs.objects.create_user(
                username = get_username,
                password = get_password,
                role = get_role,
                email = get_email,
                ecole = ecole,
                section = target_section,
                first_name = get_nom,
                is_active = get_is_active
            )
            return JsonResponse({
                'success': True,
                'message': 'Utilisateur enregistré avec succès.'
            })

@login_required
def upload_photo(request):
    if request.user.is_authenticated:
        if request.method == 'POST':
            data = request.POST
            get_logo = request.FILES.get('logo_ecole')

            # recuperer l'ecole de l'utilisateur
            ecole = request.user.ecole

            # modifier l'image
            if get_logo:
                ecole.logo = get_logo
                ecole.save()

            return JsonResponse({
                'success': True,
                'message': 'Logo mis à jour avec succès.'
            })
        else:
            return JsonResponse({
                'success': False,
                'message': 'Une erreur est survenue.'
            })

@login_required
def update_ecole(request):
    if request.user.is_authenticated:
        if request.method == 'POST':
            data = request.POST
            get_nom = data.get('nom_ecole')
            get_adresse = data.get('adresse_ecole')
            get_telephone = data.get('telephone_ecole')
            get_email = data.get('email_ecole')
            get_arreteministeriel = data.get('arreteministeriel_ecole')
            get_datecreation = data.get('datecreation_ecole')
            get_logo = request.FILES.get('logo_ecole')
            
            # recuperer l'ecole de l'utilisateur
            ecole = request.user.ecole
            
            # mettre a jour les informations
            ecole.nom = get_nom
            ecole.adresse = get_adresse
            ecole.telephone = get_telephone
            ecole.email = get_email
            ecole.arreteministeriel = get_arreteministeriel
            ecole.datecreation = get_datecreation
            if get_logo:
                ecole.logo = get_logo
            ecole.save()
            
            return JsonResponse({
                'success': True,
                'message': 'Ecole mise à jour avec succès.'
            })
        else:
            return JsonResponse({
                'success': False,
                'message': 'Une erreur est survenue.'
            })

@login_required
def nouvelle_section(request):
    if request.user.is_authenticated:
        if request.method == 'POST':
            data = request.POST
            get_section = data.get('section')
            get_ecole = request.user.ecole
            get_id = data.get('id')
            # Les checkboxes renvoient 'on' si cochées, sinon elles ne sont pas dans le POST
            get_is_active = True if data.get('is_active') == 'on' else False

            # verifier si la section id existe et on modifier
            if get_id and Section.objects.filter(id = get_id, ecole=get_ecole).exists():
                section = Section.objects.get(id = get_id, ecole=get_ecole)
                section.section = get_section
                section.ecole = get_ecole
                section.is_active = get_is_active
                section.save()
                return JsonResponse({
                    'success': True,
                    'message': 'Section mise à jour avec succès.'
                })
            
            # verifier si la section existe deja
            if Section.objects.filter(section = get_section, ecole = get_ecole).exists():
                return JsonResponse({
                    'success': False,
                    'message': 'Une section avec ce nom existe deja.'
                })
            
            # enregistrement de la section
            Section.objects.create(
                section = get_section,
                ecole = get_ecole,
                is_active = get_is_active
            )
            return JsonResponse({
                'success': True,
                'message': 'Section enregistrée avec succès.'
            })
        else:
            return JsonResponse({
                'success': False,
                'message': 'Une erreur est survenue.'
            })

@login_required
def update_profile(request):
    if request.method == 'POST':
        user = request.user
        data = request.POST
        
        get_nom = data.get('first_name')
        get_postnom = data.get('last_name')
        get_email = data.get('email')
        get_username = data.get('username')
        get_photo = request.FILES.get('photo')
        
        # Validation
        if not get_username or not get_email:
            return JsonResponse({'success': False, 'message': 'Le nom d\'utilisateur et l\'email sont requis.'})
            
        # Check if username exists for another user
        if Utilisateurs.objects.filter(username=get_username).exclude(id=user.id).exists():
            return JsonResponse({'success': False, 'message': 'Ce nom d\'utilisateur est déjà utilisé.'})
            
        # Check if email exists for another user
        if Utilisateurs.objects.filter(email=get_email).exclude(id=user.id).exists():
            return JsonResponse({'success': False, 'message': 'Cet email est déjà utilisé.'})
            
        user.first_name = get_nom
        user.last_name = get_postnom
        user.username = get_username
        user.email = get_email
        
        if get_photo:
            user.photo = get_photo
            
        user.save()
        
        return JsonResponse({'success': True, 'message': 'Profil mis à jour avec succès.'})
    
    return JsonResponse({'success': False, 'message': 'Méthode non autorisée.'})
