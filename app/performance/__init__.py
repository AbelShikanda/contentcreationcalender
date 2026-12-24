"""Performance tracking, aggregation and client reporting helpers."""
from .metrics import (
    ACTION_FIELDS,
    METRIC_FIELDS,
    build_performance_snapshot,
    compute_targets,
    derive_metrics,
    format_money,
    format_number,
    format_pct,
    serialize_boost_profile,
    serialize_image,
)
from .charts import svg_bar_chart, svg_hbar_chart, svg_line_chart
from .meta import (
    MetaError,
    fetch_ad_insights,
    fetch_ad_status,
    fetch_placement_insights,
    normalize_account_id,
    test_connection,
)

__all__ = [
    "ACTION_FIELDS",
    "METRIC_FIELDS",
    "build_performance_snapshot",
    "compute_targets",
    "derive_metrics",
    "format_money",
    "format_number",
    "format_pct",
    "serialize_boost_profile",
    "serialize_image",
    "svg_bar_chart",
    "svg_hbar_chart",
    "svg_line_chart",
    "MetaError",
    "fetch_ad_insights",
    "fetch_ad_status",
    "fetch_placement_insights",
    "normalize_account_id",
    "test_connection",
]
