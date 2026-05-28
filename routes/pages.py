from __future__ import annotations

from flask import Blueprint, redirect, render_template

from services.icsim_service import DEFAULT_WSL_USER

bp = Blueprint("pages", __name__)


@bp.route("/")
def index():
    return redirect("/app#home")


@bp.route("/app")
def dashboard_page():
    return render_template("dashboard.html", title="VIGAS Dashboard", default_wsl_user=DEFAULT_WSL_USER)


@bp.route("/ics")
def ics_page():
    return redirect("/app#ics")


@bp.route("/cs")
def cs_page():
    return redirect("/app#cs")


@bp.route("/icsim")
def icsim_page():
    return redirect("/app#icsim")


@bp.route("/spectrum")
def spectrum_page():
    return redirect("/app#spectrum")


@bp.route("/flux")
def flux_page():
    return redirect("/app#flux")


@bp.route("/polar")
def polar_page():
    return redirect("/app#polar")
