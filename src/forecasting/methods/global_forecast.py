"""
Global-only forecast method.
Pipeline: Global data → Baseline → Adjustments → Final forecast
"""

import pandas as pd
import logging
from typing import Dict, Optional

from ..models.baseline_factory import BaselineModelFactory
from ..adjustments import calculate_unified_adjustment

logger = logging.getLogger(__name__)


def forecast_global_only(
    unified_data: Dict,
    config: Dict,
    analyzed_news: Optional[pd.DataFrame] = None
) -> Dict:
    """
    Global-only forecast without country distribution.
    
    Args:
        unified_data: Unified data structure
        config: Configuration dictionary
        analyzed_news: Global news analysis (DataFrame or dict with 'data' key)
    
    Returns:
        Dictionary with forecast results
    """
    logger.info("Starting Global-Only forecast method")
    logger.info(f"News data type received: {type(analyzed_news)}")
    
    # Extract news data from different formats
    news_data = None
    news_format = "none"
    
    if isinstance(analyzed_news, dict):
        # Handle new dictionary format
        news_type = analyzed_news.get('type')
        if news_type == 'global_news':
            news_data = analyzed_news.get('data')
            news_format = "dictionary_global_news"
            logger.info("Extracted news from dictionary format (global_news type)")
        else:
            # Try to use the dictionary as-is (backward compatibility)
            news_data = analyzed_news
            news_format = "dictionary_unknown"
            logger.warning(f"Unknown dictionary format with type: {news_type}")
    
    elif isinstance(analyzed_news, pd.DataFrame):
        # Traditional DataFrame format
        news_data = analyzed_news
        news_format = "dataframe"
        logger.info("Using traditional DataFrame format for news")
    
    elif analyzed_news is None:
        logger.info("No news data provided")
    
    else:
        # Unexpected format, try to use as-is
        news_data = analyzed_news
        news_format = f"unknown_{type(analyzed_news).__name__}"
        logger.warning(f"Unexpected news data format: {type(analyzed_news)}")
    
    # Extract global data
    global_market = unified_data.get('market_value', {}).get('global', pd.DataFrame())
    global_indicators = unified_data.get('indicators', {}).get('global', pd.DataFrame())
    
    if global_market.empty:
        return {'error': 'No global market data available'}
    
    # Step 1: Generate baseline forecast
    baseline_forecast = BaselineModelFactory.generate_baseline_forecast(
        global_market,
        config.get('forecast_method', '3-yr CAGR'),
        config['hist_cutoff'],
        config['forecast_until']
    )
    
    # Step 2: Apply unified adjustment (override impact/decay via calibration if available)
    cfg = dict(config)
    cal_scope = {}
    # Extract calibration from dict payload or DataFrame attrs
    if isinstance(analyzed_news, dict):
        cal_scope = (analyzed_news.get('calibration') or {}).get('global', {})
        news_data = analyzed_news.get('data') if analyzed_news.get('type') == 'global_news' else news_data
    elif isinstance(news_data, pd.DataFrame):
        try:
            cal_scope = getattr(news_data, 'attrs', {}).get('calibration', {})
        except Exception:
            cal_scope = {}
    # Inject overrides just-in-time
    aw = dict(cfg.get('adjustment_weights', {}))
    if cal_scope:
        aw['impact_multiplier'] = cal_scope.get('impact_multiplier', aw.get('impact_multiplier', 1.5))
        cfg['long_term_decay_rate'] = cal_scope.get('long_term_decay_rate', cfg.get('long_term_decay_rate', 0.60))
        cfg['adjustment_weights'] = aw

    adjusted_forecast, adjustment_details = calculate_unified_adjustment(
        baseline_forecast,
        news_data,
        global_indicators,
        cfg
    )

    # Store what was applied
    adjustments_applied = []
    if adjustment_details.get('news_contribution', 0) != 0:
        adjustments_applied.append('news')
    if adjustment_details.get('indicator_contribution', 0) != 0:
        adjustments_applied.append('indicators')

    logger.info(f"Global-Only forecast complete: {adjustments_applied}")

    return {
        'global_forecast': adjusted_forecast,
        'forecast': adjusted_forecast,  # Keep both for compatibility
        'baseline': baseline_forecast,
        'analyzed_news': news_data if isinstance(news_data, pd.DataFrame) else pd.DataFrame(),
        'adjustment_details': {'global': adjustment_details},
        'method': 'global_only',
        'adjustments_applied': adjustments_applied,
        'metadata': {
            'data_points': len(global_market),
            'has_indicators': not global_indicators.empty,
            'has_news': news_data is not None and hasattr(news_data, 'empty') and not news_data.empty,
            'news_articles_count': len(news_data) if isinstance(news_data, pd.DataFrame) else 0,
            'news_format': news_format,
            'news_applied': 'news' in adjustments_applied,
            'forecast_years': list(range(config['hist_cutoff'] + 1, config['forecast_until'] + 1)),
            'adjustment_breakdown': {'global': adjustment_details}
        }
    }
