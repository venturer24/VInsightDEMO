from waktu import hari_ini_wib
import io
from datetime import date, datetime, timedelta

from flask import Blueprint, render_template, request, send_file, flash, redirect, url_for
from flask_login import login_required, current_user
from openpyxl import Workbook
from openpyxl.styles import Font
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet

from extensions import db
from models import Transaksi, TransaksiItem, Produk, RekomendasiBundling
from paket_utils import pro_required

laporan_bp = Blueprint("laporan", __name__)


def _parse_tanggal(teks, default):
    try:
        return datetime.strptime(teks, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return default


def _rentang_default():
    hari_ini = hari_ini_wib()
    return hari_ini.replace(day=1), hari_ini


def _ambil_rentang():
    default_mulai, default_selesai = _rentang_default()
    mulai = _parse_tanggal(request.args.get("dari"), default_mulai)
    selesai = _parse_tanggal(request.args.get("sampai"), default_selesai)
    if mulai > selesai:
        mulai, selesai = selesai, mulai
    return mulai, selesai


def _baris_penjualan_profit(umkm_id, mulai, selesai):
    """Baris laporan penjualan & profit per transaksi dalam rentang tanggal."""
    transaksi_list = (
        Transaksi.query.filter(
            Transaksi.umkm_id == umkm_id,
            Transaksi.tanggal >= mulai,
            Transaksi.tanggal <= selesai,
        )
        .order_by(Transaksi.tanggal.asc(), Transaksi.created_at.asc())
        .all()
    )
    baris = []
    for t in transaksi_list:
        baris.append(
            {
                "tanggal": t.tanggal,
                "sumber": t.source,
                "total": float(t.total),
                "hpp": t.total_hpp,
                "profit": t.profit,
                "margin_persen": t.margin_persen,
            }
        )
    return baris


@laporan_bp.route("/laporan")
@login_required
@pro_required
def index():
    mulai, selesai = _ambil_rentang()
    return render_template("laporan.html", mulai=mulai, selesai=selesai)


@laporan_bp.route("/laporan/penjualan-profit.xlsx")
@login_required
@pro_required
def penjualan_profit_xlsx():
    mulai, selesai = _ambil_rentang()
    baris = _baris_penjualan_profit(current_user.umkm_id, mulai, selesai)

    wb = Workbook()
    ws = wb.active
    ws.title = "Penjualan & Profit"

    ws.append([f"Laporan Penjualan & Profit — {current_user.umkm.nama_usaha}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([f"Periode: {mulai.strftime('%d-%m-%Y')} s.d. {selesai.strftime('%d-%m-%Y')}"])
    ws.append([])

    header = ["Tanggal", "Sumber", "Total Omzet", "Total HPP", "Profit", "Margin (%)"]
    ws.append(header)
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)

    total_omzet = total_hpp = total_profit = 0.0
    for b in baris:
        ws.append(
            [
                b["tanggal"].strftime("%d-%m-%Y"),
                b["sumber"],
                b["total"],
                b["hpp"],
                b["profit"],
                round(b["margin_persen"], 1),
            ]
        )
        total_omzet += b["total"]
        total_hpp += b["hpp"]
        total_profit += b["profit"]

    ws.append([])
    ws.append(["Total", "", total_omzet, total_hpp, total_profit, ""])
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)

    for kolom, lebar in zip("ABCDEF", (14, 12, 16, 16, 16, 12)):
        ws.column_dimensions[kolom].width = lebar

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    nama_file = f"laporan_penjualan_profit_{mulai.isoformat()}_{selesai.isoformat()}.xlsx"
    return send_file(
        buf,
        as_attachment=True,
        download_name=nama_file,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@laporan_bp.route("/laporan/penjualan-profit.pdf")
@login_required
@pro_required
def penjualan_profit_pdf():
    mulai, selesai = _ambil_rentang()
    baris = _baris_penjualan_profit(current_user.umkm_id, mulai, selesai)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), topMargin=1.5 * cm, bottomMargin=1.5 * cm)
    styles = getSampleStyleSheet()
    elemen = [
        Paragraph(f"Laporan Penjualan &amp; Profit — {current_user.umkm.nama_usaha}", styles["Title"]),
        Paragraph(
            f"Periode: {mulai.strftime('%d-%m-%Y')} s.d. {selesai.strftime('%d-%m-%Y')}",
            styles["Normal"],
        ),
        Spacer(1, 0.5 * cm),
    ]

    data = [["Tanggal", "Sumber", "Total Omzet", "Total HPP", "Profit", "Margin (%)"]]
    total_omzet = total_hpp = total_profit = 0.0
    for b in baris:
        data.append(
            [
                b["tanggal"].strftime("%d-%m-%Y"),
                b["sumber"],
                f"Rp {b['total']:,.0f}".replace(",", "."),
                f"Rp {b['hpp']:,.0f}".replace(",", "."),
                f"Rp {b['profit']:,.0f}".replace(",", "."),
                f"{b['margin_persen']:.1f}%",
            ]
        )
        total_omzet += b["total"]
        total_hpp += b["hpp"]
        total_profit += b["profit"]

    data.append(
        [
            "Total",
            "",
            f"Rp {total_omzet:,.0f}".replace(",", "."),
            f"Rp {total_hpp:,.0f}".replace(",", "."),
            f"Rp {total_profit:,.0f}".replace(",", "."),
            "",
        ]
    )

    tabel = Table(data, repeatRows=1)
    tabel.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#004AAD")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
            ]
        )
    )
    elemen.append(tabel)
    doc.build(elemen)
    buf.seek(0)

    nama_file = f"laporan_penjualan_profit_{mulai.isoformat()}_{selesai.isoformat()}.pdf"
    return send_file(buf, as_attachment=True, download_name=nama_file, mimetype="application/pdf")


@laporan_bp.route("/laporan/bundling.pdf")
@login_required
@pro_required
def bundling_pdf():
    rekom_list = (
        RekomendasiBundling.query.filter_by(umkm_id=current_user.umkm_id)
        .order_by(RekomendasiBundling.lift.desc())
        .all()
    )

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), topMargin=1.5 * cm, bottomMargin=1.5 * cm)
    styles = getSampleStyleSheet()
    elemen = [
        Paragraph(f"Daftar Rekomendasi Bundling — {current_user.umkm.nama_usaha}", styles["Title"]),
        Paragraph(f"Dicetak: {hari_ini_wib().strftime('%d-%m-%Y')}", styles["Normal"]),
        Spacer(1, 0.5 * cm),
    ]

    data = [["Produk", "Support", "Confidence", "Lift", "Harga Bundle", "Status"]]
    for r in rekom_list:
        data.append(
            [
                r.nama_gabungan,
                f"{float(r.support or 0) * 100:.1f}%",
                f"{float(r.confidence or 0) * 100:.1f}%",
                f"{float(r.lift or 0):.2f}",
                f"Rp {float(r.harga_bundle or 0):,.0f}".replace(",", "."),
                r.status,
            ]
        )

    if len(data) == 1:
        elemen.append(Paragraph("Belum ada rekomendasi bundling.", styles["Normal"]))
    else:
        tabel = Table(data, repeatRows=1)
        tabel.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#004AAD")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                    ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                ]
            )
        )
        elemen.append(tabel)

    doc.build(elemen)
    buf.seek(0)
    return send_file(
        buf, as_attachment=True, download_name="laporan_rekomendasi_bundling.pdf", mimetype="application/pdf"
    )
