"""Exports Excel (.xlsx), CSV et PDF pour le module Présidents (`presidentApp`)."""
import csv
import io

from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _pdf_safe(texte):
    """Prépare une chaîne pour les polices standard ReportLab (cp1252) sans risque d'erreur."""
    if texte is None:
        return ""
    s = str(texte)
    remplacements = {
        "’": "'",
        "‘": "'",
        "“": '"',
        "”": '"',
        "—": "-",
        "–": "-",
        "•": "-",
        "…": "...",
        "\u00a0": " ",
    }
    for src, dst in remplacements.items():
        s = s.replace(src, dst)
    return s.encode("cp1252", errors="replace").decode("cp1252")


def _esc_xml(texte):
    s = _pdf_safe(texte)
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def exporter_presidents_csv(presidents, q="", equipe_nom=""):
    """Génère un export CSV UTF-8 (avec BOM unique et séparateur ';') compatible Excel."""
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="presidents_liste.csv"'
    response.write("\ufeff")

    writer = csv.writer(response, delimiter=";")
    if q or equipe_nom:
        filtres = []
        if q:
            filtres.append(f"Recherche: {q}")
        if equipe_nom:
            filtres.append(f"Équipe: {equipe_nom}")
        writer.writerow(["Filtres actifs", " | ".join(filtres)])
        writer.writerow([])

    writer.writerow([
        "ID",
        "Nom",
        "Prénom",
        "E-mail",
        "Téléphone",
        "Nationalité",
        "Date de naissance",
        "Âge",
        "Date début présidence",
        "Durée de présidence",
        "Statut",
        "Nombre d'équipes",
        "Équipes dirigées",
    ])

    for p in presidents:
        equipes_noms = [eq.nom for eq in p.equipes.all()]
        writer.writerow([
            p.pk,
            p.nom,
            p.prenom,
            p.email,
            p.telephone or "",
            p.nationalite or "",
            p.date_naissance.strftime("%d/%m/%Y") if p.date_naissance else "",
            f"{p.age} ans" if p.age is not None else "",
            p.date_debut_presidence.strftime("%d/%m/%Y") if p.date_debut_presidence else "",
            p.duree_presidence,
            "Actif" if p.is_active else "Inactif",
            len(equipes_noms),
            ", ".join(equipes_noms) if equipes_noms else "Aucune équipe",
        ])

    return response


def exporter_presidents_pdf(presidents, q="", equipe_nom=""):
    """Génère un export PDF en paysage de la liste filtrée des présidents."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title="Liste des présidents - YALLA",
    )

    styles = getSampleStyleSheet()
    style_titre = ParagraphStyle(
        "YallaTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        textColor=colors.HexColor("#1f7a3a"),
        spaceAfter=4,
    )
    style_sub = ParagraphStyle(
        "YallaSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        textColor=colors.HexColor("#4b5563"),
        spaceAfter=10,
    )
    style_cell = ParagraphStyle(
        "YallaCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#111827"),
    )
    style_head = ParagraphStyle(
        "YallaHead",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=11,
        textColor=colors.white,
    )

    elements = [Paragraph(_esc_xml("YALLA - Liste des présidents"), style_titre)]
    sous_titre_parts = [f"Total exporté : {len(presidents)} président(s)"]
    if q:
        sous_titre_parts.append(f"Recherche : {q}")
    if equipe_nom:
        sous_titre_parts.append(f"Filtre équipe : {equipe_nom}")
    elements.append(Paragraph(_esc_xml(" | ".join(sous_titre_parts)), style_sub))

    en_tetes = ["ID", "Nom & Prénom", "E-mail / Téléphone", "Nationalité", "Âge", "Durée présidence", "Statut", "Équipes dirigées"]
    donnees = [[Paragraph(_esc_xml(h), style_head) for h in en_tetes]]

    for p in presidents:
        equipes_noms = [eq.nom for eq in p.equipes.all()]
        contact = p.email + (f"\n{p.telephone}" if p.telephone else "")
        donnees.append([
            Paragraph(_esc_xml(f"#{p.pk}"), style_cell),
            Paragraph(_esc_xml(p.nom_complet), style_cell),
            Paragraph(_esc_xml(contact).replace("\n", "<br/>"), style_cell),
            Paragraph(_esc_xml(p.nationalite or "Non renseignée"), style_cell),
            Paragraph(_esc_xml(f"{p.age} ans" if p.age is not None else "-"), style_cell),
            Paragraph(_esc_xml(p.duree_presidence), style_cell),
            Paragraph(_esc_xml("Actif" if p.is_active else "Inactif"), style_cell),
            Paragraph(_esc_xml(", ".join(equipes_noms) if equipes_noms else "Aucune équipe"), style_cell),
        ])

    if len(donnees) == 1:
        donnees.append([Paragraph(_esc_xml("Aucun président ne correspond aux critères actifs."), style_cell)] + [""] * 7)

    col_widths = [16 * mm, 40 * mm, 52 * mm, 28 * mm, 18 * mm, 36 * mm, 18 * mm, 61 * mm]
    table = Table(donnees, colWidths=col_widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f7a3a")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d1d5db")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f9fafb")]),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(table)

    doc.build(elements)
    buf.seek(0)
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="presidents_liste.pdf"'
    return response


def exporter_president_detail_csv(president, equipes):
    """Génère un export CSV compatible Excel de la fiche détaillée d'un président et de ses équipes dirigées."""
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="president_{president.pk}.csv"'
    response.write("\ufeff")

    writer = csv.writer(response, delimiter=";")
    writer.writerow(["Champ", "Valeur"])
    writer.writerow(["ID", president.pk])
    writer.writerow(["Nom", president.nom])
    writer.writerow(["Prénom", president.prenom])
    writer.writerow(["E-mail", president.email])
    writer.writerow(["Téléphone", president.telephone or "Non renseigné"])
    writer.writerow(["Nationalité", president.nationalite or "Non renseignée"])
    writer.writerow([
        "Date de naissance",
        president.date_naissance.strftime("%d/%m/%Y") if president.date_naissance else "Non renseignée",
    ])
    writer.writerow(["Âge calculé", f"{president.age} ans" if president.age is not None else "Non renseigné"])
    writer.writerow([
        "Date de début de présidence",
        president.date_debut_presidence.strftime("%d/%m/%Y") if president.date_debut_presidence else "Non renseignée",
    ])
    writer.writerow(["Durée de présidence calculée", president.duree_presidence])
    writer.writerow(["Statut", "Actif" if president.is_active else "Inactif"])
    writer.writerow([])

    writer.writerow(["Équipes dirigées", "Niveau", "Pays", "Ville", "Nombre de joueurs"])
    if equipes:
        for eq in equipes:
            nb_j = getattr(eq, "nb_joueurs", None)
            if nb_j is None:
                nb_j = eq.joueurs.count()
            writer.writerow([
                eq.nom,
                eq.niveau or "Non renseigné",
                eq.pays or "Non renseigné",
                eq.ville,
                nb_j,
            ])
    else:
        writer.writerow(["Aucune équipe dirigée", "", "", "", 0])

    return response


def exporter_president_detail_pdf(president, equipes):
    """Génère un export PDF de la fiche détaillée d'un président."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"Fiche Président {president.nom_complet} - YALLA",
    )

    styles = getSampleStyleSheet()
    style_titre = ParagraphStyle(
        "YallaDetailTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=17,
        textColor=colors.HexColor("#1f7a3a"),
        spaceAfter=3,
    )
    style_section = ParagraphStyle(
        "YallaSection",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=12,
        textColor=colors.HexColor("#111827"),
        spaceBefore=10,
        spaceAfter=6,
    )
    style_sub = ParagraphStyle(
        "YallaDetailSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        textColor=colors.HexColor("#4b5563"),
        spaceAfter=10,
    )
    style_cell = ParagraphStyle(
        "YallaDetailCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=12,
        textColor=colors.HexColor("#111827"),
    )
    style_label = ParagraphStyle(
        "YallaDetailLabel",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=12,
        textColor=colors.HexColor("#374151"),
    )
    style_head = ParagraphStyle(
        "YallaDetailHead",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9,
        leading=12,
        textColor=colors.white,
    )

    elements = [
        Paragraph(_esc_xml(f"Fiche Président - {president.nom_complet}"), style_titre),
        Paragraph(_esc_xml(f"Identifiant #{president.pk} | Statut : {'Actif' if president.is_active else 'Inactif'}"), style_sub),
        Paragraph(_esc_xml("1. Informations personnelles"), style_section),
    ]

    infos = [
        ("Nom", president.nom),
        ("Prénom", president.prenom),
        ("E-mail", president.email),
        ("Téléphone", president.telephone or "Non renseigné"),
        ("Nationalité", president.nationalite or "Non renseignée"),
        (
            "Date de naissance",
            president.date_naissance.strftime("%d/%m/%Y") if president.date_naissance else "Non renseignée",
        ),
        ("Âge calculé", f"{president.age} ans" if president.age is not None else "Non renseigné"),
        (
            "Début de présidence",
            president.date_debut_presidence.strftime("%d/%m/%Y") if president.date_debut_presidence else "Non renseignée",
        ),
        ("Durée de présidence calculée", president.duree_presidence),
    ]

    table_infos = Table(
        [[Paragraph(_esc_xml(k), style_label), Paragraph(_esc_xml(v), style_cell)] for k, v in infos],
        colWidths=[65 * mm, 113 * mm],
    )
    table_infos.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d1d5db")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f3f4f6")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#ecfdf5")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    elements.append(table_infos)
    elements.append(Spacer(1, 6 * mm))
    elements.append(Paragraph(_esc_xml(f"2. Équipes dirigées ({len(equipes)})"), style_section))

    eq_rows = [[
        Paragraph(_esc_xml(h), style_head)
        for h in ["Équipe", "Niveau", "Pays", "Ville", "Joueurs"]
    ]]
    if equipes:
        for eq in equipes:
            nb_j = getattr(eq, "nb_joueurs", None)
            if nb_j is None:
                nb_j = eq.joueurs.count()
            eq_rows.append([
                Paragraph(_esc_xml(eq.nom), style_cell),
                Paragraph(_esc_xml(eq.niveau or "Non renseigné"), style_cell),
                Paragraph(_esc_xml(eq.pays or "Non renseigné"), style_cell),
                Paragraph(_esc_xml(eq.ville), style_cell),
                Paragraph(_esc_xml(str(nb_j)), style_cell),
            ])
    else:
        eq_rows.append([Paragraph(_esc_xml("Ce président ne dirige actuellement aucune équipe."), style_cell), "", "", "", ""])

    table_eq = Table(eq_rows, colWidths=[56 * mm, 28 * mm, 34 * mm, 36 * mm, 24 * mm], repeatRows=1)
    table_eq.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f7a3a")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d1d5db")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f9fafb")]),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    elements.append(table_eq)

    doc.build(elements)
    buf.seek(0)
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="president_{president.pk}.pdf"'
    return response


def _style_header_excel(ws, row_idx, max_col):
    fill = PatternFill(start_color="1F7A3A", end_color="1F7A3A", fill_type="solid")
    font = Font(bold=True, color="FFFFFF", size=11)
    thin = Side(border_style="thin", color="D1D5DB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for col in range(1, max_col + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.fill = fill
        cell.font = font
        cell.border = border
        cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[row_idx].height = 22


def _autofit_excel_columns(ws):
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = 0
        for cell in col:
            val = "" if cell.value is None else str(cell.value)
            if len(val) > max_len:
                max_len = len(val)
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 45)


def exporter_presidents_excel(presidents, q="", equipe_nom=""):
    """Génère un véritable fichier Excel (.xlsx) de la liste filtrée des présidents."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Présidents"

    thin = Side(border_style="thin", color="E5E7EB")
    cell_border = Border(left=thin, right=thin, top=thin, bottom=thin)
    zebra_fill = PatternFill(start_color="F9FAFB", end_color="F9FAFB", fill_type="solid")

    row_idx = 1
    if q or equipe_nom:
        filtres = []
        if q:
            filtres.append(f"Recherche : {q}")
        if equipe_nom:
            filtres.append(f"Équipe : {equipe_nom}")
        ws.cell(row=1, column=1, value="Filtres actifs").font = Font(bold=True, color="1F7A3A")
        ws.cell(row=1, column=2, value=" | ".join(filtres))
        row_idx = 3

    headers = [
        "ID", "Nom", "Prénom", "E-mail", "Téléphone", "Nationalité",
        "Date de naissance", "Âge", "Date début présidence",
        "Durée de présidence", "Statut", "Nombre d'équipes", "Équipes dirigées",
    ]
    for col, h in enumerate(headers, start=1):
        ws.cell(row=row_idx, column=col, value=h)
    _style_header_excel(ws, row_idx, len(headers))

    for i, p in enumerate(presidents):
        r = row_idx + 1 + i
        equipes_noms = [eq.nom for eq in p.equipes.all()]
        vals = [
            p.pk,
            p.nom,
            p.prenom,
            p.email,
            p.telephone or "",
            p.nationalite or "",
            p.date_naissance.strftime("%d/%m/%Y") if p.date_naissance else "",
            f"{p.age} ans" if p.age is not None else "",
            p.date_debut_presidence.strftime("%d/%m/%Y") if p.date_debut_presidence else "",
            p.duree_presidence,
            "Actif" if p.is_active else "Inactif",
            len(equipes_noms),
            ", ".join(equipes_noms) if equipes_noms else "Aucune équipe",
        ]
        for col, v in enumerate(vals, start=1):
            c = ws.cell(row=r, column=col, value=v)
            c.border = cell_border
            c.alignment = Alignment(vertical="center")
            if i % 2 == 1:
                c.fill = zebra_fill

    ws.freeze_panes = ws.cell(row=row_idx + 1, column=1)
    _autofit_excel_columns(ws)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    response = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="presidents_liste.xlsx"'
    return response


def exporter_president_detail_excel(president, equipes):
    """Génère un classeur Excel (.xlsx) détaillé pour un président et ses équipes dirigées."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Fiche Président"

    thin = Side(border_style="thin", color="D1D5DB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    label_fill = PatternFill(start_color="F3F4F6", end_color="F3F4F6", fill_type="solid")

    ws.cell(row=1, column=1, value="Champ")
    ws.cell(row=1, column=2, value="Valeur")
    _style_header_excel(ws, 1, 2)

    infos = [
        ("ID", president.pk),
        ("Nom", president.nom),
        ("Prénom", president.prenom),
        ("E-mail", president.email),
        ("Téléphone", president.telephone or "Non renseigné"),
        ("Nationalité", president.nationalite or "Non renseignée"),
        ("Date de naissance", president.date_naissance.strftime("%d/%m/%Y") if president.date_naissance else "Non renseignée"),
        ("Âge calculé", f"{president.age} ans" if president.age is not None else "Non renseigné"),
        ("Date de début de présidence", president.date_debut_presidence.strftime("%d/%m/%Y") if president.date_debut_presidence else "Non renseignée"),
        ("Durée de présidence calculée", president.duree_presidence),
        ("Statut", "Actif" if president.is_active else "Inactif"),
    ]
    for idx, (k, v) in enumerate(infos, start=2):
        c1 = ws.cell(row=idx, column=1, value=k)
        c2 = ws.cell(row=idx, column=2, value=v)
        c1.font = Font(bold=True, color="374151")
        c1.fill = label_fill
        c1.border = border
        c2.border = border

    start_eq = len(infos) + 3
    eq_headers = ["Équipes dirigées", "Niveau", "Pays", "Ville", "Nombre de joueurs"]
    for col, h in enumerate(eq_headers, start=1):
        ws.cell(row=start_eq, column=col, value=h)
    _style_header_excel(ws, start_eq, len(eq_headers))

    if equipes:
        for i, eq in enumerate(equipes, start=1):
            r = start_eq + i
            nb_j = getattr(eq, "nb_joueurs", None)
            if nb_j is None:
                nb_j = eq.joueurs.count()
            vals = [eq.nom, eq.niveau or "Non renseigné", eq.pays or "Non renseigné", eq.ville, nb_j]
            for col, v in enumerate(vals, start=1):
                c = ws.cell(row=r, column=col, value=v)
                c.border = border
    else:
        c = ws.cell(row=start_eq + 1, column=1, value="Aucune équipe dirigée")
        c.border = border

    _autofit_excel_columns(ws)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    response = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="president_{president.pk}.xlsx"'
    return response
