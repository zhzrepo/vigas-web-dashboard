from __future__ import annotations

from flask import Flask

from .browse_routes import bp as browse_bp
from .cache_routes import bp as cache_bp
from .calc_routes import bp as calc_bp
from .ccd_routes import bp as ccd_bp
from .flux_routes import bp as flux_bp
from .icsim_routes import bp as icsim_bp
from .pages import bp as pages_bp
from .spectrum_routes import bp as spectrum_bp


def register_routes(app: Flask) -> None:
    app.register_blueprint(pages_bp)
    app.register_blueprint(cache_bp)
    app.register_blueprint(browse_bp)
    app.register_blueprint(calc_bp)
    app.register_blueprint(icsim_bp)
    app.register_blueprint(spectrum_bp)
    app.register_blueprint(flux_bp)
    app.register_blueprint(ccd_bp)
