from datetime import date
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas


def _date_courte(d):
    return d.strftime('%d/%m/%Y')


def _nom_complet(eleve):
    parts = [eleve.nom, eleve.postnom or '', eleve.prenom]
    return ' '.join(p for p in parts if p).strip().upper()


def _classe_label(inscription):
    return inscription.classe.classe


def _option_label(inscription):
    option = getattr(inscription.classe, 'option', None)
    return option.option if option else None


def _draw_wrapped_text(c, text, x, y, max_width, font='Times-Roman', size=12, line_height=16):
    c.setFont(font, size)
    words = text.split()
    line = ''
    for word in words:
        trial = f"{line} {word}".strip()
        if c.stringWidth(trial, font, size) <= max_width:
            line = trial
        else:
            if line:
                c.drawString(x, y, line)
                y -= line_height
            line = word
    if line:
        c.drawString(x, y, line)
        y -= line_height
    return y


def _draw_label_value(c, y, label, value, label_x, value_x, size=12):
    c.setFont('Times-Roman', size)
    c.drawString(label_x, y, label)
    c.drawString(value_x, y, str(value))
    return y - 18


def _draw_centered_lines(c, y, lines, font='Helvetica-Bold', size=11, line_height=14):
    c.setFont(font, size)
    for line in lines:
        if line:
            c.drawCentredString(A4[0] / 2, y, line)
            y -= line_height
    return y


def build_attestation_pdf(eleve, ecole, section, annee, inscription, signataire=''):
    buffer = BytesIO()
    width, height = A4
    margin = 1.5 * cm
    content_left = margin + 1.2 * cm
    content_right = width - margin - 1.2 * cm
    text_width = content_right - content_left
    label_x = content_left + 0.4 * cm
    value_x = content_left + 5.8 * cm

    c = canvas.Canvas(buffer, pagesize=A4)

    # Bordure fine noire (comme le modèle)
    c.setStrokeColor(colors.black)
    c.setLineWidth(1)
    c.rect(margin, margin, width - 2 * margin, height - 2 * margin)

    y = height - margin - 1.2 * cm

    # Logo centré
    if ecole.logo:
        try:
            logo_path = Path(ecole.logo.path)
            if logo_path.is_file():
                logo_w, logo_h = 3.2 * cm, 2.4 * cm
                c.drawImage(
                    str(logo_path),
                    (width - logo_w) / 2,
                    y - logo_h,
                    width=logo_w,
                    height=logo_h,
                    preserveAspectRatio=True,
                    mask='auto',
                )
                y -= logo_h + 0.5 * cm
        except (ValueError, OSError):
            pass

    # En-tête centré
    header_lines = [ecole.nom.upper()]
    if section:
        header_lines.append(section.section.upper())
    ville = ecole.ville or ecole.province or ''
    if ville:
        header_lines.append(ville.upper())
    y = _draw_centered_lines(c, y, header_lines, font='Helvetica-Bold', size=11, line_height=15)
    y -= 0.8 * cm

    # Titre
    c.setFont('Helvetica-Bold', 16)
    c.drawCentredString(width / 2, y, 'ATTESTATION DE SCOLARITÉ')
    y -= 1.4 * cm

    # Introduction
    c.setFillColor(colors.black)
    c.setFont('Times-Roman', 12)
    intro = (
        f"Le Directeur / La Directrice de {ecole.nom} atteste que :"
    )
    y = _draw_wrapped_text(c, intro, content_left, y, text_width)
    y -= 0.5 * cm

    # Bloc informations élève (labels alignés)
    nom = _nom_complet(eleve)
    matricule = eleve.matricule or '—'
    naissance = _date_courte(eleve.datenaissance) if eleve.datenaissance else '—'
    lieu_naiss = eleve.lieunaissance or '—'
    sexe = eleve.sexe or '—'
    num_inscription = str(inscription.id)[:8].upper()

    y = _draw_label_value(c, y, "L'Elève(e) :", nom, label_x, value_x)
    y = _draw_label_value(c, y, 'Matricule :', matricule, label_x, value_x)
    y = _draw_label_value(c, y, 'Né(e) le :', naissance, label_x, value_x)
    y = _draw_label_value(c, y, 'Lieu de naissance :', lieu_naiss, label_x, value_x)
    y = _draw_label_value(c, y, 'Sexe :', sexe, label_x, value_x)
    y = _draw_label_value(c, y, "N° d'inscription :", num_inscription, label_x, value_x)
    y -= 0.3 * cm

    # Confirmation d'inscription
    annee_label = annee.annee if annee else '—'
    lieu_etablissement = ecole.ville or ecole.province or ecole.nom
    inscription_text = (
        f"Est régulièrement inscrit(e) à {ecole.nom} de {lieu_etablissement} "
        f"pour l'année scolaire {annee_label}."
    )
    y = _draw_wrapped_text(c, inscription_text, content_left, y, text_width)
    y -= 0.4 * cm

    # Classe / option en gras
    classe = _classe_label(inscription)
    c.setFont('Times-Bold', 12)
    c.drawString(content_left, y, f"Classe : {classe}")
    y -= 18
    option = _option_label(inscription)
    if option:
        c.drawString(content_left, y, f"Option : {option}")
        y -= 18
    y -= 0.3 * cm

    # Clause légale
    conclusion = (
        "Cette attestation est délivrée à l'intéressé(e), sur sa demande, "
        "pour servir et valoir ce que de droit."
    )
    y = _draw_wrapped_text(c, conclusion, content_left, y, text_width)
    y -= 1.2 * cm

    # Date et signature (alignées à droite)
    aujourd_hui = _date_courte(date.today())
    lieu_signature = ecole.ville or ecole.province or '—'
    sig_x = content_right

    c.setFont('Times-Roman', 12)
    c.drawRightString(sig_x, y, f"Fait à {lieu_signature} le : {aujourd_hui}")
    y -= 2.8 * cm

    c.setFont('Times-Roman', 11)
    c.drawRightString(sig_x, y, 'Le Directeur / La Directrice')
    y -= 14
    c.setFont('Times-Italic', 10)
    c.drawRightString(sig_x, y, 'Pour le Directeur et par délégation')
    y -= 2 * cm

    if signataire:
        c.setFont('Times-Bold', 11)
        c.drawRightString(sig_x, y, signataire.upper())

    # Pied de page
    footer_y = margin + 2.2 * cm
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.5)
    c.line(content_left, footer_y + 1.4 * cm, content_right, footer_y + 1.4 * cm)

    c.setFont('Times-Roman', 9)
    c.setFillColor(colors.black)
    adresse_footer = ecole.adresse or ''
    if adresse_footer:
        c.drawCentredString(width / 2, footer_y + 0.9 * cm, f"{ecole.nom}. {adresse_footer}")
    else:
        c.drawCentredString(width / 2, footer_y + 0.9 * cm, ecole.nom)

    contact_parts = []
    if ecole.telephone:
        contact_parts.append(f"Tel : {ecole.telephone}")
    if ecole.email:
        contact_parts.append(f"Email : {ecole.email}")
    if contact_parts:
        c.drawCentredString(width / 2, footer_y + 0.4 * cm, ' / '.join(contact_parts))

    c.setFont('Times-Italic', 8)
    c.drawCentredString(
        width / 2,
        footer_y - 0.2 * cm,
        "Il appartient à l'intéressé(e) d'en faire des photocopies certifiées conformes.",
    )

    c.showPage()
    c.save()
    buffer.seek(0)
    return buffer
