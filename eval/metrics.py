"""Re-export of metrics aggregation (canonical implementation in backend.app.eval_metrics)."""

from backend.app.eval_metrics import aggregate_metrics

__all__ = ["aggregate_metrics"]
