from flask import Blueprint, current_app, render_template
from flask_login import login_required, current_user

from paket_utils import (
    BATAS_AI_INSIGHT_BULANAN_FREE,
    BATAS_ANALISIS_BULANAN_FREE,
    BATAS_ANALISIS_PROMO_BULANAN_FREE,
    BATAS_IMPOR_TRANSAKSI_BULANAN_FREE,
    BATAS_PRODUK_FREE,
    sisa_kuota_ai_insight,
    sisa_kuota_analisis_bundling,
    sisa_kuota_analisis_promo,
    sisa_kuota_impor_transaksi,
    sisa_kuota_produk,
)

from blueprints.payment import harga_pro_untuk

paket_bp = Blueprint("paket", __name__)


@paket_bp.route("/paket")
@login_required
def index():
    # Tidak ada rute upgrade/downgrade manual: Pro aktif lewat pembayaran
    # (blueprint payment) dan kembali ke Free otomatis saat pro_sampai lewat.
    umkm = current_user.umkm
    harga_pro, promo_sampai = harga_pro_untuk(umkm)
    harga_normal = current_app.config["MIDTRANS_PRO_PRICE_NORMAL"]
    return render_template(
        "paket.html",
        umkm=umkm,
        harga_pro=harga_pro,
        harga_normal=harga_normal,
        promo_aktif=harga_pro < harga_normal,
        promo_bulan=current_app.config["PRO_PROMO_BULAN"],
        batas_impor_bulanan=BATAS_IMPOR_TRANSAKSI_BULANAN_FREE,
        batas_analisis_bulanan=BATAS_ANALISIS_BULANAN_FREE,
        batas_analisis_promo_bulanan=BATAS_ANALISIS_PROMO_BULANAN_FREE,
        batas_ai_bulanan=BATAS_AI_INSIGHT_BULANAN_FREE,
        batas_produk=BATAS_PRODUK_FREE,
        sisa_impor=sisa_kuota_impor_transaksi(umkm),
        sisa_analisis=sisa_kuota_analisis_bundling(umkm),
        sisa_analisis_promo=sisa_kuota_analisis_promo(umkm),
        sisa_ai=sisa_kuota_ai_insight(umkm),
        sisa_produk=sisa_kuota_produk(umkm),
    )
