from flask import Blueprint, current_app, jsonify, request, render_template, url_for
from flask_login import current_user, login_required

from ai.context_builder import build_ai_context
from ai.assistant_service import ask_vinsight_ai, MAX_QUESTION_CHARS
from ai.fallback import build_fallback_answer
from extensions import db, limiter
from sqlalchemy.exc import SQLAlchemyError
from paket_utils import (
    BATAS_AI_INSIGHT_BULANAN_FREE,
    bisa_tanya_ai,
    catat_ai_insight,
    sisa_kuota_ai_insight,
)
from ai.integration_diagnostics import configuration_status, probe_flow
from ai.errors import public_ai_error
from ai.demo_scenarios import get_demo_scenarios
from ai.actionable_insights import build_actionable_sources
from ai.impact_tracking import build_promo_impact_context

ai_bp = Blueprint("ai_insight", __name__, url_prefix="/api/ai")


@ai_bp.route("/", methods=["GET"])
@login_required
def page():
    """VInsight AI Assistant UI.

    The browser talks only to VInsight's authenticated API; it never receives
    Langflow/Gemini credentials and never accesses the database directly.
    """
    return render_template(
        "ai_assistant.html",
        sisa_kuota=sisa_kuota_ai_insight(current_user.umkm),
        batas_kuota=BATAS_AI_INSIGHT_BULANAN_FREE,
    )


@ai_bp.route("/context", methods=["GET"])
@login_required
def context():
    """Return AI-safe context for the currently active UMKM/cabang.

    Read-only: exposes the same UMKM-scoped context that is sent to the AI
    (Gemini via Langflow) so it can be inspected; it never calls the model.
    """
    try:
        days = int(request.args.get("days", 30))
    except ValueError:
        return jsonify({"ok": False, "error": "days harus berupa angka."}), 400

    days = max(1, min(days, 365))
    data = build_ai_context(current_user.umkm, days=days)
    return jsonify({"ok": True, "data": data})


@ai_bp.route("/health", methods=["GET"])
@login_required
def health():
    """Safe configuration status; does not call the model."""
    status = configuration_status()
    # Jangan expose alamat internal Langflow ke browser.
    status.pop("base_url", None)
    return jsonify({"ok": True, **status})


@ai_bp.route("/diagnostics", methods=["POST"])
@login_required
def diagnostics():
    """Run diagnostics only for the active UMKM owner."""
    if getattr(current_user, "role", None) != "owner":
        return jsonify({"ok": False, "error": "Akses hanya untuk owner."}), 403
    return jsonify(probe_flow())


@ai_bp.route("/impact", methods=["GET"])
@login_required
def impact():
    """Return read-only before/after promo and bundling measurements."""
    try:
        limit = int(request.args.get("limit", 20))
    except ValueError:
        return jsonify({"ok": False, "error": "limit harus berupa angka."}), 400
    limit = max(1, min(limit, 50))
    return jsonify({"ok": True, "data": build_promo_impact_context(current_user.umkm_id, limit=limit)})


@ai_bp.route("/scenarios", methods=["GET"])
@login_required
def scenarios():
    """Return curated example prompts shown as quick-question chips."""
    return jsonify({"ok": True, "data": get_demo_scenarios()})


@ai_bp.route("/chat", methods=["POST"])
@login_required
@limiter.limit("10/minute; 100/day")
def chat():
    """Ask VInsight AI using only the active UMKM's data context.

    Jika AI (Langflow/Gemini) gagal, kembalikan jawaban ringkas yang dibangun
    langsung dari data (tanpa LLM) dengan "fallback": true.
    """
    payload = request.get_json(silent=True) or {}
    question = str(payload.get("question", "")).strip()
    history = payload.get("history", [])
    if not isinstance(history, list):
        return jsonify({"ok": False, "error": "history harus berupa array."}), 400
    try:
        days = int(payload.get("days", 30))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "days harus berupa angka."}), 400

    days = max(1, min(days, 365))
    if not question:
        return jsonify({"ok": False, "error": "Pertanyaan tidak boleh kosong."}), 400
    if len(question) > MAX_QUESTION_CHARS:
        return jsonify({
            "ok": False,
            "error": f"Pertanyaan terlalu panjang. Maksimal {MAX_QUESTION_CHARS} karakter.",
        }), 400

    # Kuota bulanan paket Free (Pro tanpa batas). Dicek sebelum memanggil AI;
    # kuota baru dikurangi setelah AI benar-benar menjawab (lihat bawah).
    boleh, sisa_kuota = bisa_tanya_ai(current_user.umkm)
    if not boleh:
        return jsonify({
            "ok": False,
            "kuota_habis": True,
            "error": (
                f"Kuota AI Insight paket Free sudah habis bulan ini "
                f"(maksimal {BATAS_AI_INSIGHT_BULANAN_FREE} pertanyaan per bulan). "
                "Upgrade ke Pro untuk pertanyaan tanpa batas."
            ),
        }), 403

    try:
        context_data = build_ai_context(current_user.umkm, days=days)
    except Exception as exc:
        # Data sendiri gagal dibaca: tidak ada yang bisa dijadikan fallback.
        return jsonify({"ok": False, "error": public_ai_error(exc)}), 502

    ai_menjawab = False
    try:
        result = ask_vinsight_ai(current_user.umkm, question, days=days, history=history)
        result["fallback"] = False
        ai_menjawab = True
    except Exception as exc:
        # Jangan bocorkan credential, URL internal, atau stack trace ke browser;
        # detail teknis hanya masuk log server.
        current_app.logger.warning("AI gagal, memakai mode ringkas: %s: %s", type(exc).__name__, exc)
        result = build_fallback_answer(context_data)
        # Alasan singkat yang aman (tanpa URL/key) supaya UI bisa menampilkannya.
        result["fallback_reason"] = public_ai_error(exc)

    # IDs have already been grounded against the active UMKM. Generate URLs
    # server-side so the LLM can never invent navigation targets.
    result["actionable_sources"] = build_actionable_sources(result, context_data, url_for)
    result["impact_context"] = context_data.get("efektivitas_promo", {})

    # Hanya jawaban AI yang berhasil yang mengurangi kuota; mode ringkas
    # (fallback) karena AI gagal tidak dihitung. Gagal mencatat tidak boleh
    # menggagalkan jawaban yang sudah jadi.
    if ai_menjawab:
        try:
            catat_ai_insight(db, current_user.umkm_id)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.warning("Gagal mencatat pemakaian AI Insight", exc_info=True)

    return jsonify({
        "ok": True,
        "data": result,
        "kuota_sisa": sisa_kuota_ai_insight(current_user.umkm),
    })
