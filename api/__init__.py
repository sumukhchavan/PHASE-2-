"""
api/__init__.py
───────────────
API Integration Layer package for the Hybrid SVM-RF DDoS Detection Framework.

This module acts as the central communication hub between all project
components:
  - Simulation Engine  (simulation/)
  - Ryu SDN Controller (ryu_controller/)
  - Detection Module   (detection/)
  - Mitigation Module  (mitigation/)
  - Alert System       (alerts/)
  - Dashboard          (dashboard/)
  - Future Clients     (mobile / desktop)

The API ONLY routes requests and events. It never contains ML logic
and never performs predictions.

Usage
-----
    from api import create_api_app
    app, socketio = create_api_app()
    socketio.run(app, host="0.0.0.0", port=5001)
"""

from api.app import create_api_app

__all__ = ["create_api_app"]
__version__ = "1.0.0"
