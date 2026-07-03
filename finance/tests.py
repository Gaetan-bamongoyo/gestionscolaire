from datetime import date

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import Client, TestCase

from finance.models import Frais, Paiement, RepartitionFrais
from gestionscolaire.fonctions import get_eleve_for_user, repartitions_frais_classe
from scolaireapp.models import (
    AnneeScolaires,
    Classes,
    Eleves,
    Inscriptions,
    Parents,
)
from user.models import Ecole, Section

from .views import _reste_a_payer_eleve, _situation_financiere_eleve


class FinanceBusinessTests(TestCase):
    def setUp(self):
        self.ecole = Ecole.objects.create(
            nom='Test Ecole',
            adresse='Adresse',
            telephone=1,
            email='test@ecole.com',
            arreteministeriel='AR-001',
            datecreation=date(2020, 1, 1),
            ville='Kinshasa',
            province='Kinshasa',
        )
        self.section = Section.objects.create(section='Primaire', ecole=self.ecole)
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='compta',
            password='pass1234',
            role='comptable',
            ecole=self.ecole,
            section=self.section,
            email='compta@ecole.com',
        )
        self.annee = AnneeScolaires.objects.create(
            annee='2025-2026',
            ecole=self.ecole,
            is_active=True,
        )
        self.classe = Classes.objects.create(
            classe='1A',
            section=self.section,
            ecole=self.ecole,
        )
        self.parent = Parents.objects.create(
            nom='Parent',
            prenom='Test',
            profession='Commercant',
            adresse='Kinshasa',
            telephone=999888777,
        )
        self.eleve = Eleves.objects.create(
            nom='Eleve',
            postnom='Test',
            prenom='Un',
            sexe='M',
            lieunaissance='Kinshasa',
            datenaissance=date(2012, 5, 10),
            telephone=111222333,
            adresse='Kinshasa',
            parent=self.parent,
            ecole=self.ecole,
        )
        Inscriptions.objects.create(
            eleve=self.eleve,
            classe=self.classe,
            annee=self.annee,
        )

        frais_global = Frais.objects.create(
            frais=100000,
            annee=self.annee,
            section=self.section,
            ecole=self.ecole,
            classe=None,
        )
        self.rep_global = RepartitionFrais.objects.create(
            motif='Inscription',
            frais=frais_global,
            section=self.section,
            ecole=self.ecole,
            annee=self.annee,
            montant=50000,
        )

        frais_classe = Frais.objects.create(
            frais=200000,
            annee=self.annee,
            section=self.section,
            ecole=self.ecole,
            classe=self.classe,
        )
        self.rep_classe = RepartitionFrais.objects.create(
            motif='T1',
            frais=frais_classe,
            section=self.section,
            ecole=self.ecole,
            annee=self.annee,
            montant=100000,
        )

    def test_repartitions_include_global_frais(self):
        reps = repartitions_frais_classe(
            self.classe, self.ecole, self.section, self.annee
        )
        self.assertEqual(reps.count(), 2)

    def test_reste_a_payer_includes_global_frais(self):
        reste, erreur = _reste_a_payer_eleve(
            self.eleve, self.ecole, self.section, self.annee
        )
        self.assertIsNone(erreur)
        self.assertEqual(reste, 150000)

    def test_create_paiement_applies_to_global_frais_first(self):
        client = Client()
        client.login(username='compta', password='pass1234')
        response = client.post(
            '/finance/create_paiement/',
            {
                'eleve_id': str(self.eleve.id),
                'frais_montant': 50000,
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['success'])

        paiement = Paiement.objects.get(eleve=self.eleve)
        self.assertEqual(paiement.frais_id, self.rep_global.id)
        self.assertEqual(paiement.montant, 50000)

    def test_unique_inscription_constraint(self):
        with self.assertRaises(IntegrityError):
            Inscriptions.objects.create(
                eleve=self.eleve,
                classe=self.classe,
                annee=self.annee,
            )

    def test_get_eleve_for_user_blocks_other_ecole(self):
        autre_ecole = Ecole.objects.create(
            nom='Autre Ecole',
            adresse='Adresse',
            telephone=2,
            email='autre@ecole.com',
            arreteministeriel='AR-002',
            datecreation=date(2021, 1, 1),
        )
        user_model = get_user_model()
        autre_user = user_model.objects.create_user(
            username='admin2',
            password='pass1234',
            role='admin',
            ecole=autre_ecole,
            section=self.section,
            email='admin2@ecole.com',
        )
        self.assertIsNone(get_eleve_for_user(autre_user, self.eleve.id))

    def test_verifier_paiement_accessible_sans_login(self):
        reference = 'REC-TESTPUBLIC'
        Paiement.objects.create(
            eleve=self.eleve,
            frais=self.rep_global,
            montant=50000,
            annee=self.annee,
            ecole=self.ecole,
            section=self.section,
            user=self.user,
            reference=reference,
        )
        client = Client()
        response = client.get(f'/finance/verif/{reference}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reference)

    def test_situation_financiere_coherente(self):
        Paiement.objects.create(
            eleve=self.eleve,
            frais=self.rep_global,
            montant=50000,
            annee=self.annee,
            ecole=self.ecole,
            section=self.section,
            user=self.user,
            reference='REC-A',
        )
        Paiement.objects.create(
            eleve=self.eleve,
            frais=self.rep_classe,
            montant=70000,
            annee=self.annee,
            ecole=self.ecole,
            section=self.section,
            user=self.user,
            reference='REC-B',
        )
        situation = _situation_financiere_eleve(
            self.eleve, self.ecole, self.section, self.annee
        )
        self.assertEqual(situation['total_prevu'], 150000)
        self.assertEqual(situation['total_paye_annee'], 120000)
        self.assertEqual(situation['reste'], 30000)
        self.assertEqual(
            situation['total_prevu'],
            situation['total_paye_annee'] + situation['reste'],
        )

    def test_rapport_ignore_paiements_hors_tranches_applicables(self):
        autre_classe = Classes.objects.create(
            classe='2B',
            section=self.section,
            ecole=self.ecole,
        )
        frais_autre = Frais.objects.create(
            frais=50000,
            annee=self.annee,
            section=self.section,
            ecole=self.ecole,
            classe=autre_classe,
        )
        rep_autre = RepartitionFrais.objects.create(
            motif='Autre classe',
            frais=frais_autre,
            section=self.section,
            ecole=self.ecole,
            annee=self.annee,
            montant=200000,
        )
        Paiement.objects.create(
            eleve=self.eleve,
            frais=rep_autre,
            montant=320,
            annee=self.annee,
            ecole=self.ecole,
            section=self.section,
            user=self.user,
            reference='REC-HORS',
        )
        situation = _situation_financiere_eleve(
            self.eleve, self.ecole, self.section, self.annee
        )
        self.assertEqual(situation['total_prevu'], 150000)
        self.assertEqual(situation['total_paye_annee'], 0)
        self.assertEqual(situation['reste'], 150000)

    def test_ajax_rapports_financiers_coherent(self):
        Paiement.objects.create(
            eleve=self.eleve,
            frais=self.rep_global,
            montant=50000,
            annee=self.annee,
            ecole=self.ecole,
            section=self.section,
            user=self.user,
            reference='REC-R1',
        )
        client = Client()
        client.login(username='compta', password='pass1234')
        response = client.get('/finance/ajax_rapports_financiers/?periode=year')
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        row = payload['rows'][0]
        self.assertEqual(row['total_frais'], 150000)
        self.assertEqual(row['total_paye'], 50000)
        self.assertEqual(row['reste'], 100000)
        self.assertEqual(row['total_frais'], row['total_paye'] + row['reste'])
