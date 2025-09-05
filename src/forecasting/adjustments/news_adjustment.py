"""
News-based forecast adjustments.
"""

import pandas as pd
import numpy as np
from typing import Dict, Tuple, Optional
from .base import BaseAdjustment
from .temporal_decay import TemporalDecay


class NewsAdjustment(BaseAdjustment):
    """Calculate and apply news-based adjustments to forecasts."""
    
    def __init__(
        self,
        weight: float = 0.7,
        impact_multiplier: float = 1.5,
        confidence_multiplier: float = 1.0
    ):
        """
        Initialize news adjustment.
        
        Args:
            weight: Weight of news adjustment (0-1)
            impact_multiplier: Multiplier for adjustment impact
            confidence_multiplier: Confidence in news data (0-1)
        """
        super().__init__(weight, impact_multiplier)
        self.confidence_multiplier = confidence_multiplier
        self.adjustment_value = 0.0
        self.temporal_decay = TemporalDecay()
    
    def _recency_weighted_mean(self, df: pd.DataFrame, half_life_days: int) -> float:
        """
        Calculate recency-weighted mean of growth rates.
        
        Args:
            df: DataFrame with 'growth_rate' and 'date' columns
            half_life_days: Half-life period in days for exponential decay
            
        Returns:
            Weighted mean growth rate
        """
        # Defensive: handle numeric and date conversions
        x = pd.to_numeric(df.get('growth_rate'), errors='coerce')
        d = pd.to_datetime(df.get('date'), errors='coerce')
        
        # Filter valid data
        m = x.notna() & d.notna()
        if not m.any():
            return float('nan')
        
        # Calculate age in days from current time
        age_days = (pd.Timestamp.utcnow() - d[m]).dt.days.clip(lower=0)
        
        # Calculate weights using half-life formula: weight(t) = 0.5 ** (age_days / half_life)
        # Ensure half_life is positive to avoid division issues
        half_life_days = max(1, abs(half_life_days))
        w = np.power(0.5, age_days / half_life_days)
        
        return float(np.average(x[m], weights=w))
    
    def calculate(self, data: pd.DataFrame, config: Dict) -> float:
        """
        Calculate news-based adjustment from analyzed news data.
        
        Args:
            data: News data with growth_rate columns
            config: Configuration parameters
            
        Returns:
            Total news adjustment value
        """
        # Filter relevant & valid
        if data is None or data.empty:
            self.adjustment_value = 0.0
            return self.adjustment_value
        
        df = data.copy()
        if 'relevant' in df.columns:
            df = df[df['relevant'] == 1]
        
        # Filter for relevant news (non-zero growth rate)
        df = df[df['growth_rate'] != 0]
        
        if df.empty:
            self.adjustment_value = 0.0
            return self.adjustment_value
        
        # Single recency half-life (days)
        hl = int(config.get('news_half_life_days', 90))  # new single setting
        
        # Single recency-weighted average (percentage -> decimal)
        news_avg_pct = self._recency_weighted_mean(df, hl)  # returns % value
        if pd.isna(news_avg_pct):
            news_avg_pct = df.get('growth_rate', pd.Series([0.0])).mean()
        
        self.adjustment_value = (news_avg_pct / 100.0) * self.confidence_multiplier
        
        # Bound to sane limits
        self.adjustment_value = self.validate_adjustment(self.adjustment_value, -0.3, 0.3)
        
        return self.adjustment_value
    
    def apply(
        self,
        baseline_df: pd.DataFrame,
        data: pd.DataFrame,
        config: Dict
    ) -> Tuple[pd.DataFrame, Dict]:
        """
        Apply news adjustment to baseline forecast with temporal decay.
        
        Args:
            baseline_df: Baseline forecast DataFrame
            data: News data
            config: Configuration parameters
            
        Returns:
            Tuple of (adjusted DataFrame, adjustment details)
        """
        # Compute single avg
        news_avg = self.calculate(data, config)
        
        adjusted_df = baseline_df.copy()
        forecast_mask = adjusted_df['type'] == 'Forecast'
        forecast_years = adjusted_df[forecast_mask]['year'].values
        
        # One decay function over horizon
        temporal_decay = TemporalDecay(
            short_term_horizon=None,  # not used now
            long_term_decay_rate=float(config.get('long_term_decay_rate', 0.6))
        )
        
        weights = config.get('adjustment_weights', {})
        news_weight = float(weights.get('news_weight', 0.7))
        impact_multiplier = float(weights.get('impact_multiplier', 1.5))
        
        year_adjustments = {}
        total_years = len(forecast_years)
        
        for i, year in enumerate(forecast_years):
            decay = temporal_decay.calculate_news_decay(i, total_years)  # single curve using exponential decay
            
            # NEWS branch = News_Weight × Impact_Multiplier × news_avg × Temporal_Decay(year)
            news_term = news_weight * impact_multiplier * news_avg * decay
            
            # Apply only the news branch here; the indicator branch is added in unified flow
            adj_factor = 1.0 + news_term
            
            year_mask = (adjusted_df['year'] == year) & forecast_mask
            adjusted_df.loc[year_mask, 'value_hat'] *= adj_factor
            
            year_adjustments[year] = {
                'news_pct': news_term * 100.0,
                'news_avg_pct': news_avg * 100.0,
                'decay': decay,
            }
        
        self.details = {
            'news_adjustment': news_avg * 100.0,
            'confidence_multiplier': self.confidence_multiplier,
            'year_adjustments': year_adjustments,
            'total_contribution': float(np.mean([v['news_pct'] for v in year_adjustments.values()])) if year_adjustments else 0.0,
        }
        
        return adjusted_df, self.get_details()
    
    def apply_with_confidence(
        self,
        baseline_df: pd.DataFrame,
        data: pd.DataFrame,
        config: Dict,
        confidence: float
    ) -> Tuple[pd.DataFrame, Dict]:
        """
        Apply news adjustment with specific confidence level.
        
        Args:
            baseline_df: Baseline forecast DataFrame
            data: News data
            config: Configuration parameters
            confidence: Confidence multiplier for this application
            
        Returns:
            Tuple of (adjusted DataFrame, adjustment details)
        """
        original_confidence = self.confidence_multiplier
        self.confidence_multiplier = confidence
        result = self.apply(baseline_df, data, config)
        self.confidence_multiplier = original_confidence
        return result