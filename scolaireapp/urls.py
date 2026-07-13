from django.urls import path
from .views import *

app_name = 'scolaire'

urlpatterns = [
    path('classe', classePage, name='classe'),
    path('enregistrement', enregistreInscription, name='enregistrement'),
    path('recherche_parent/', rechercheParent, name='recherche_parent'),
    path('recherche_eleve/', rechercheEleve, name='recherche_eleve_inscription'),
    path('setting', settingPage, name='setting'),
    path('inscription', inscriptionPage, name='inscription'),
    path('nouvelle_classe', saveClasse, name='nouvelle_classe'),
    path('nouvelle_annee', create_annee, name='nouvelle_annee'),
    path('modifier_page/<str:id>', modifierPage, name='modifier_page'),
    path('modifier_eleve', modifierEleve, name='modifier_eleve'),
    path('nouvelle_option', create_option, name='nouvelle_option'),
    path('profil/<uuid:id>/', profilEleve, name='profil_eleve'),
    path('profil/<uuid:id>/attestation/', attestation_scolarite, name='attestation_scolarite'),
    path('profil/<uuid:id>/carte/', carte_eleve, name='carte_eleve'),
    path('upload_photo/<uuid:id>/', uploadPhoto, name='upload_photo'),
    path('reinscrire/<uuid:id>/', reinscrireEleve, name='reinscrire_eleve'),
    path('devise/', create_devise, name='create_devise'),
]