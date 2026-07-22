"""
api/routes.py
─────────────
Master Blueprint registration for the API integration layer.

This module is the single place where all blueprints are registered
with the Flask application and all service dependencies are injected.

Dependency Injection Pattern
----------------------------
Each blueprint module exposes an init_*() function. This function
receives the shared SimulationManager and config module, and stores
them as module-level variables so route handlers can access them.

This pattern avoids:
  - Global singletons (except the SimulationManager itself)
  - Circular imports
  - Tight coupling between blueprints

Call Order
----------
  1. create_simulation_manager() — creates the shared SimulationManager
  2. register_blueprints(app, sim, cfg) — injects sim into all blueprints
     and registers them with the Flask app

Usage
-----
Called once by api/app.py inside the create_api_app() factory:

    from api.routes import register_blueprints, create_simulation_manager
    sim = create_simulation_manager()
    register_blueprints(app, sim, cfg)
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from flask import Flask

if TYPE_CHECKING:
    from simulation.simulation_manager import SimulationManager

logger = logging.getLogger("api.routes")


# ──────────────────────────────────────────────────────────────────────────────
# SimulationManager Factory
# ──────────────────────────────────────────────────────────────────────────────

def create_simulation_manager() -> "SimulationManager":
    """
    Instantiate and return the shared SimulationManager.

    This is the ONLY place in the api/ module where SimulationManager
    is imported and created. All other files receive it via injection.

    Returns
    -------
    SimulationManager
        A freshly initialised simulation manager (state: IDLE).
    """
    try:
        from simulation.simulation_manager import SimulationManager
        sim = SimulationManager()
        logger.info("SimulationManager created successfully.")
        return sim
    except Exception as exc:
        logger.critical("Failed to create SimulationManager: %s", exc)
        raise


# ──────────────────────────────────────────────────────────────────────────────
# Blueprint Registration
# ──────────────────────────────────────────────────────────────────────────────

def register_blueprints(
    app: Flask,
    sim: "SimulationManager",
    cfg,
) -> None:
    """
    Register all API blueprints with the Flask application.

    Injects the shared SimulationManager and config into each blueprint
    via their init_*() function before registration.

    Parameters
    ----------
    app : Flask
        The Flask application instance.
    sim : SimulationManager
        The shared simulation manager instance.
    cfg : module
        The api.config module.
    """
    # ── Health ────────────────────────────────────────────────────────────────
    from api.health_api import health_bp, init_health
    init_health(sim, cfg)
    app.register_blueprint(health_bp)
    logger.info("Registered: health_bp")

    # ── Simulation ────────────────────────────────────────────────────────────
    from api.simulation_api import simulation_bp, init_simulation
    init_simulation(sim)
    app.register_blueprint(simulation_bp)
    logger.info("Registered: simulation_bp")

    # ── Statistics ────────────────────────────────────────────────────────────
    from api.statistics_api import statistics_bp, init_statistics
    init_statistics(sim)
    app.register_blueprint(statistics_bp)
    logger.info("Registered: statistics_bp")

    # ── Prediction ────────────────────────────────────────────────────────────
    from api.prediction_api import prediction_bp, init_prediction
    max_pred = getattr(cfg, "MAX_PREDICTION_HISTORY", 200)
    init_prediction(max_history=max_pred)
    app.register_blueprint(prediction_bp)
    logger.info("Registered: prediction_bp")

    # ── XAI (Explainable AI) ──────────────────────────────────────────────────
    from api.xai_api import xai_bp
    app.register_blueprint(xai_bp)
    logger.info("Registered: xai_bp")

    # ── Logs ──────────────────────────────────────────────────────────────────
    from api.logs_api import logs_bp, init_logs
    max_logs   = getattr(cfg, "MAX_LOG_HISTORY", 500)
    max_alerts = getattr(cfg, "MAX_ALERT_HISTORY", 100)
    init_logs(max_logs=max_logs, max_alerts=max_alerts)
    app.register_blueprint(logs_bp)
    logger.info("Registered: logs_bp")

    # ── Controller ────────────────────────────────────────────────────────────
    from api.controller_api import controller_bp, init_controller
    init_controller(cfg)
    app.register_blueprint(controller_bp)
    logger.info("Registered: controller_bp")

    logger.info("All API blueprints registered successfully.")

