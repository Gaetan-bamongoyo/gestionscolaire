from django.urls import path
from .views import *

app_name = 'finance'

urlpatterns = [
    path('comptabilite/', comptabilitePage, name='comptabilite'),
    path('create_frais', create_frais, name='create_frais'),
    path('create_repartition', create_repartition_frais, name='create_repartition'),
    path('recherche_frais_repartition/', recherche_frais_repartition, name='recherche_frais_repartition'),
    path('recherche_eleve/', recherche_eleve, name='recherche_eleve_finance'),
    path('recherche_montant_tranche/', recherche_montant_tranche, name='recherche_montant_tranche'),
    path('recherche_frais_classe/', recherche_frais_classe, name='recherche_frais_classe'),
    path('create_paiement/', create_paiement, name='create_paiement'),
    path('delete_paiement/<str:id>/', delete_paiement, name='delete_paiement'),
    path('recu/<str:id>/', get_recu, name='recu'), 
    path('verif/<str:reference>/', verifier_paiement, name='verifier_paiement'),
    path('ajax_rapports_financiers/', ajax_rapports_financiers, name='ajax_rapports_financiers'),
    path('rapport/imprimer/', imprimer_rapport, name='imprimer_rapport'),
    path('parametre_recouvrement/', save_parametre_recouvrement, name='save_parametre_recouvrement'),
    path('recouvrement/', recouvrement_page, name='recouvrement'),
    path('recouvrement/scan/', scanner_recouvrement, name='scanner_recouvrement'),
    path('create_paiement_profil_eleve/<uuid:id>/', create_paiement_profil_eleve, name='create_paiement_profil_eleve'),
]