"""
detection/xai_explainer.py
──────────────────────────
Explainable AI (XAI) module for the Hybrid SVM-RF DDoS detector.

Uses SHAP TreeExplainer on the trained Random Forest model to produce
per-prediction feature attribution scores.  The SVM component is not
directly explainable with TreeSHAP, so the RF (the feature-selection
backbone of the hybrid) serves as the explanation model.

Design rules
------------
- NEVER retrain any model.
- Load the same saved_model/ artefacts as HybridDetector.
- Lazy-initialise the SHAP explainer on first use (avoids startup cost).
- Thread-safe singleton via a module-level lock.
- On-demand only — never called during simulation ticks.

Public API
----------
    from detection.xai_explainer import XAIExplainer
    explainer = XAIExplainer()              # singleton, loads once
    result    = explainer.explain(features) # list[float], length 41 or 15
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any, Dict, List, Optional

import numpy as np
import joblib

logger = logging.getLogger(__name__)

# ── Paths (mirrors HybridDetector) ────────────────────────────────────────────
_BASE_DIR    = os.path.dirname(os.path.abspath(__file__))
_MODEL_DIR   = os.path.join(_BASE_DIR, '..', 'ml_model', 'saved_model')

# ── NSL-KDD full feature name list (41 features, 0-indexed) ───────────────────
# These are the raw column names BEFORE feature selection.
# Source: KDDTrain+.txt column order used in preprocess.py
_ALL_FEATURE_NAMES: List[str] = [
    'duration',                    # 0
    'protocol_type',               # 1
    'service',                     # 2
    'flag',                        # 3
    'src_bytes',                   # 4
    'dst_bytes',                   # 5
    'land',                        # 6
    'wrong_fragment',              # 7
    'urgent',                      # 8
    'hot',                         # 9
    'num_failed_logins',           # 10
    'logged_in',                   # 11
    'num_compromised',             # 12
    'root_shell',                  # 13
    'su_attempted',                # 14
    'num_root',                    # 15
    'num_file_creations',          # 16
    'num_shells',                  # 17
    'num_access_files',            # 18
    'num_outbound_cmds',           # 19
    'is_host_login',               # 20
    'is_guest_login',              # 21
    'count',                       # 22
    'srv_count',                   # 23
    'serror_rate',                 # 24
    'srv_serror_rate',             # 25
    'rerror_rate',                 # 26
    'srv_rerror_rate',             # 27
    'same_srv_rate',               # 28
    'diff_srv_rate',               # 29
    'srv_diff_host_rate',          # 30
    'dst_host_count',              # 31
    'dst_host_srv_count',          # 32
    'dst_host_same_srv_rate',      # 33
    'dst_host_diff_srv_rate',      # 34
    'dst_host_same_src_port_rate', # 35
    'dst_host_srv_diff_host_rate', # 36
    'dst_host_serror_rate',        # 37
    'dst_host_srv_serror_rate',    # 38
    'dst_host_rerror_rate',        # 39
    'dst_host_srv_rerror_rate',    # 40
]

# Human-readable display names for the dashboard
_DISPLAY_NAMES: Dict[str, str] = {
    'duration':                    'Duration',
    'protocol_type':               'Protocol Type',
    'service':                     'Service',
    'flag':                        'TCP Flag',
    'src_bytes':                   'Src Bytes',
    'dst_bytes':                   'Dst Bytes',
    'land':                        'Land Attack',
    'wrong_fragment':              'Wrong Fragment',
    'urgent':                      'Urgent Packets',
    'hot':                         'Hot Indicators',
    'num_failed_logins':           'Failed Logins',
    'logged_in':                   'Logged In',
    'num_compromised':             'Compromised',
    'root_shell':                  'Root Shell',
    'su_attempted':                'SU Attempted',
    'num_root':                    'Root Cmds',
    'num_file_creations':          'File Creations',
    'num_shells':                  'Shells',
    'num_access_files':            'Access Files',
    'num_outbound_cmds':           'Outbound Cmds',
    'is_host_login':               'Host Login',
    'is_guest_login':              'Guest Login',
    'count':                       'Conn Count',
    'srv_count':                   'Srv Count',
    'serror_rate':                 'SYN Error Rate',
    'srv_serror_rate':             'Srv SYN Err Rate',
    'rerror_rate':                 'REJ Error Rate',
    'srv_rerror_rate':             'Srv REJ Err Rate',
    'same_srv_rate':               'Same Srv Rate',
    'diff_srv_rate':               'Diff Srv Rate',
    'srv_diff_host_rate':          'Srv Diff Host Rate',
    'dst_host_count':              'Dst Host Count',
    'dst_host_srv_count':          'Dst Host Srv Count',
    'dst_host_same_srv_rate':      'Dst Same Srv Rate',
    'dst_host_diff_srv_rate':      'Dst Diff Srv Rate',
    'dst_host_same_src_port_rate': 'Same Src Port Rate',
    'dst_host_srv_diff_host_rate': 'Srv Diff Host Rate',
    'dst_host_serror_rate':        'Dst SYN Err Rate',
    'dst_host_srv_serror_rate':    'Dst Srv SYN Err',
    'dst_host_rerror_rate':        'Dst REJ Err Rate',
    'dst_host_srv_rerror_rate':    'Dst Srv REJ Err',
}

# Representative feature vectors for on-demand explanation when no
# real feature vector is available from the simulation.
# Values are post-scaling approximations for each traffic type.
_REPRESENTATIVE_VECTORS: Dict[str, List[float]] = {
    # Normal TCP connection profile (HTTP)
    'NORMAL': [
        0.0,   # duration
        1.0,   # protocol_type (TCP=1)
        21.0,  # service (http=21)
        10.0,  # flag (SF=10)
        181.0, # src_bytes
        5450.0,# dst_bytes
        0.0,   # land
        0.0,   # wrong_fragment
        0.0,   # urgent
        0.0,   # hot
        0.0,   # num_failed_logins
        1.0,   # logged_in
        0.0,   # num_compromised
        0.0,   # root_shell
        0.0,   # su_attempted
        0.0,   # num_root
        0.0,   # num_file_creations
        0.0,   # num_shells
        0.0,   # num_access_files
        0.0,   # num_outbound_cmds
        0.0,   # is_host_login
        0.0,   # is_guest_login
        8.0,   # count
        8.0,   # srv_count
        0.0,   # serror_rate
        0.0,   # srv_serror_rate
        0.0,   # rerror_rate
        0.0,   # srv_rerror_rate
        1.0,   # same_srv_rate
        0.0,   # diff_srv_rate
        0.0,   # srv_diff_host_rate
        9.0,   # dst_host_count
        9.0,   # dst_host_srv_count
        1.0,   # dst_host_same_srv_rate
        0.0,   # dst_host_diff_srv_rate
        0.11,  # dst_host_same_src_port_rate
        0.0,   # dst_host_srv_diff_host_rate
        0.0,   # dst_host_serror_rate
        0.0,   # dst_host_srv_serror_rate
        0.0,   # dst_host_rerror_rate
        0.0,   # dst_host_srv_rerror_rate
    ],
    # SYN Flood DDoS profile — high serror_rate, many connections, tiny src_bytes
    'SYN_FLOOD': [
        0.0,   # duration (no connection established)
        1.0,   # protocol_type (TCP)
        0.0,   # service (private/unknown)
        5.0,   # flag (S0 — SYN only, no response)
        0.0,   # src_bytes
        0.0,   # dst_bytes
        0.0,   # land
        0.0,   # wrong_fragment
        0.0,   # urgent
        0.0,   # hot
        0.0,   # num_failed_logins
        0.0,   # logged_in
        0.0,   # num_compromised
        0.0,   # root_shell
        0.0,   # su_attempted
        0.0,   # num_root
        0.0,   # num_file_creations
        0.0,   # num_shells
        0.0,   # num_access_files
        0.0,   # num_outbound_cmds
        0.0,   # is_host_login
        0.0,   # is_guest_login
        511.0, # count (maximum connections in window)
        511.0, # srv_count
        1.0,   # serror_rate (100% SYN errors)
        1.0,   # srv_serror_rate
        0.0,   # rerror_rate
        0.0,   # srv_rerror_rate
        1.0,   # same_srv_rate
        0.0,   # diff_srv_rate
        0.0,   # srv_diff_host_rate
        255.0, # dst_host_count
        255.0, # dst_host_srv_count
        1.0,   # dst_host_same_srv_rate
        0.0,   # dst_host_diff_srv_rate
        0.06,  # dst_host_same_src_port_rate
        0.0,   # dst_host_srv_diff_host_rate
        1.0,   # dst_host_serror_rate
        1.0,   # dst_host_srv_serror_rate
        0.0,   # dst_host_rerror_rate
        0.0,   # dst_host_srv_rerror_rate
    ],
    # UDP Flood — high volume, udp protocol
    'UDP_FLOOD': [
        0.0, 2.0, 0.0, 10.0, 105.0, 146.0, 0.0, 0.0, 0.0, 0.0,
        0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
        0.0, 0.0, 511.0, 511.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0,
        0.0, 255.0, 255.0, 1.0, 0.0, 0.07, 0.0, 0.0, 0.0, 0.0, 0.0,
    ],
    # ICMP Flood — icmp protocol
    'ICMP_FLOOD': [
        0.0, 0.0, 40.0, 10.0, 1032.0, 0.0, 0.0, 0.0, 0.0, 0.0,
        0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
        0.0, 0.0, 511.0, 511.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0,
        0.0, 255.0, 255.0, 1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0,
    ],
}


class XAIExplainer:
    """
    Singleton SHAP explainer for the trained Random Forest model.

    Usage
    -----
        explainer = XAIExplainer()
        result    = explainer.explain(features, packet_type='SYN_FLOOD')

    The first call to explain() initialises the shap.TreeExplainer (once).
    Subsequent calls are ~5ms each.
    """

    _instance: Optional['XAIExplainer'] = None
    _lock     = threading.Lock()

    def __new__(cls, model_dir: str = _MODEL_DIR) -> 'XAIExplainer':
        with cls._lock:
            if cls._instance is None:
                obj = super().__new__(cls)
                obj._ready    = False
                obj._shap_exp = None
                obj._rf       = None
                obj._scaler   = None
                obj._indices  = None
                obj._model_dir = model_dir
                cls._instance = obj
            return cls._instance

    # ── Lazy initialisation ───────────────────────────────────────────────────

    def _ensure_ready(self) -> None:
        """Load models and build TreeExplainer on first use."""
        if self._ready:
            return
        with self._lock:
            if self._ready:
                return
            self._load()

    def _load(self) -> None:
        """Load RF, scaler, indices and build shap.TreeExplainer."""
        try:
            import shap  # lazy import — avoids import cost on startup
        except ImportError:
            raise RuntimeError(
                "SHAP is not installed. Run: pip install shap"
            )

        rf_path      = os.path.join(self._model_dir, 'rf_model.pkl')
        scaler_path  = os.path.join(self._model_dir, 'scaler.pkl')
        indices_path = os.path.join(self._model_dir, 'feature_indices.pkl')

        self._rf      = joblib.load(rf_path)
        self._scaler  = joblib.load(scaler_path) if os.path.exists(scaler_path) else None
        self._indices = joblib.load(indices_path)

        # Build TreeExplainer from the RF model (no background data needed)
        self._shap_exp = shap.TreeExplainer(self._rf)
        self._ready    = True
        logger.info(
            "XAIExplainer ready. RF n_features=%d, selected=%d",
            len(_ALL_FEATURE_NAMES), len(self._indices)
        )

    # ── Public API ─────────────────────────────────────────────────────────────

    def explain(
        self,
        raw_features: Optional[List[float]] = None,
        packet_type:  str = 'NORMAL',
        top_n:        int = 10,
    ) -> Dict[str, Any]:
        """
        Generate a SHAP explanation for a single prediction.

        Parameters
        ----------
        raw_features : list[float] | None
            Full 41-dimensional raw feature vector (before scaling/selection).
            If None, a representative vector for packet_type is used.
        packet_type  : str
            'NORMAL', 'SYN_FLOOD', 'UDP_FLOOD', 'ICMP_FLOOD', or 'ARP'.
            Used to pick the representative vector when raw_features is None.
        top_n        : int
            How many top features to return (default 10).

        Returns
        -------
        dict with keys:
            feature_names   : list[str]  — selected feature display names
            shap_values     : list[float]— SHAP value per selected feature
            feature_values  : list[float]— actual (scaled) input values
            base_value      : float      — SHAP base (expected) value
            prediction      : str        — 'DDoS' or 'Normal'
            confidence      : float      — predicted probability
            top_features    : list[dict] — top_n features sorted by |shap|
            summary         : str        — human-readable explanation
        """
        self._ensure_ready()

        # ── 1. Choose feature vector ──────────────────────────────────────────
        if raw_features is None:
            ptype = packet_type.upper()
            vec   = _REPRESENTATIVE_VECTORS.get(
                ptype,
                _REPRESENTATIVE_VECTORS['NORMAL']
            )
        else:
            vec = list(raw_features)

        # Pad or trim to exactly 41 features
        if len(vec) < 41:
            vec = vec + [0.0] * (41 - len(vec))
        elif len(vec) > 41:
            vec = vec[:41]

        X_raw = np.array(vec, dtype=float).reshape(1, -1)

        # ── 2. Scale & select (mirrors HybridDetector.predict) ───────────────
        X_scaled = self._scaler.transform(X_raw) if self._scaler else X_raw.copy()
        X_sel    = X_scaled[:, self._indices]          # shape (1, 15)

        # ── 3. Predict ────────────────────────────────────────────────────────
        rf_proba   = self._rf.predict_proba(X_sel)[0]
        label_idx  = int(np.argmax(rf_proba))
        confidence = float(rf_proba[label_idx])
        prediction = 'DDoS' if label_idx == 1 else 'Normal'

        # ── 4. SHAP values ────────────────────────────────────────────────────
        shap_vals = self._shap_exp.shap_values(X_sel)
        # shap_vals shape for binary: (2, 1, n_features) or (1, n_features)
        if isinstance(shap_vals, list):
            # class 1 (DDoS) SHAP values
            sv = np.array(shap_vals[1]).flatten()
        else:
            sv = np.array(shap_vals).flatten()

        base_val = float(self._shap_exp.expected_value[1]
                         if isinstance(self._shap_exp.expected_value, (list, np.ndarray))
                         else self._shap_exp.expected_value)

        # ── 5. Map back to feature names ──────────────────────────────────────
        selected_raw_names = [_ALL_FEATURE_NAMES[i] for i in self._indices]
        selected_disp_names = [_DISPLAY_NAMES.get(n, n) for n in selected_raw_names]
        selected_vals       = X_sel[0].tolist()

        # ── 6. Build top-N list (sorted by |shap|) ────────────────────────────
        ranked = sorted(
            zip(selected_disp_names, sv.tolist(), selected_vals),
            key=lambda t: abs(t[1]),
            reverse=True,
        )[:top_n]

        top_features = [
            {
                'name':    name,
                'impact':  round(impact, 5),
                'value':   round(val, 4),
                'direction': 'attack' if impact > 0 else 'normal',
            }
            for name, impact, val in ranked
        ]

        # ── 7. Summary sentence ───────────────────────────────────────────────
        summary = _build_summary(prediction, top_features)

        return {
            'feature_names':  selected_disp_names,
            'shap_values':    [round(v, 5) for v in sv.tolist()],
            'feature_values': [round(v, 4) for v in selected_vals],
            'base_value':     round(base_val, 5),
            'prediction':     prediction,
            'confidence':     round(confidence, 4),
            'top_features':   top_features,
            'summary':        summary,
            'packet_type':    packet_type,
        }


# ── Helper ─────────────────────────────────────────────────────────────────────

def _build_summary(prediction: str, top_features: List[Dict]) -> str:
    """Build a one-sentence plain-English explanation."""
    if not top_features:
        return f"Classified as {prediction}."

    top3 = [f['name'] for f in top_features[:3]]
    drivers = ', '.join(top3)

    if prediction == 'DDoS':
        return (
            f"DDoS attack detected — high influence from {drivers}. "
            f"These features pushed the classification toward an attack."
        )
    else:
        return (
            f"Normal traffic — {drivers} indicate benign connection patterns. "
            f"No significant attack signals detected."
        )


# ── Quick self-test ────────────────────────────────────────────────────────────

if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    print("Testing XAIExplainer...")
    exp = XAIExplainer()

    for ptype in ['NORMAL', 'SYN_FLOOD', 'UDP_FLOOD']:
        result = exp.explain(packet_type=ptype)
        print(f"\n── {ptype} ──────────────────────")
        print(f"  Prediction : {result['prediction']}  (conf={result['confidence']:.3f})")
        print(f"  Summary    : {result['summary']}")
        print(f"  Top 5 features:")
        for f in result['top_features'][:5]:
            bar = '██' if f['direction'] == 'attack' else '░░'
            print(f"    {bar}  {f['name']:30s}  impact={f['impact']:+.4f}  val={f['value']:.3f}")
