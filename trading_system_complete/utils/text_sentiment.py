"""
Text Sentiment Feature Extractor
==================================
Converts text sources (news headlines, pre-market commentary, Zerodha notes,
trading documents, economic announcements) into numeric sentiment FEATURES
that are added to master_trading_feature_table.

Architecture:
  1. TextBlobSentiment  – built-in, zero-dependency, instant
  2. FinBERT (optional) – downloaded once, uses transformers library
     more accurate for financial text; run on GPU if available

Sources used:
  - pre_market_sentiment.news_sentiment_score (text → update existing score)
  - news_sentiment_feed (headlines table)
  - budget_and_macro_events (event names/descriptions)
  - news_and_events (daily headlines)
  - Optional: local .txt/.pdf files in data/trading_docs/

Output columns populated in master_trading_feature_table:
  - news_sentiment_score     (already exists, partially filled)
  - volatility_impact_score  (high-impact events boost this)
  - macro_event_impact       (macro event proximity score)
  - unexpected_news_impact   (0 = no surprise, 100 = very surprising)

How it integrates:
  - Runs once per trading day at market open (9:00) via EOD/pre-market scheduler
  - Updates master_trading_feature_table for that day's candles
  - Also called by feature_imputer.backfill_all() for historical sentiment
"""

import os
import sys
import re
import math
from datetime import datetime, date, timedelta
from typing import Dict, List, Optional, Tuple
import numpy as np
import pandas as pd
from loguru import logger

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from utils.database import db as _db_singleton

# ── FinBERT optional import ────────────────────────────────────────────────────
_FINBERT_AVAILABLE = False
_finbert_tokenizer = None
_finbert_model     = None

def _try_load_finbert():
    """Lazy-load FinBERT (ProsusAI/finbert) on first use. Falls back silently."""
    global _FINBERT_AVAILABLE, _finbert_tokenizer, _finbert_model
    if _FINBERT_AVAILABLE:
        return True
    try:
        from transformers import AutoTokenizer, AutoModelForSequenceClassification
        import torch
        _finbert_tokenizer = AutoTokenizer.from_pretrained('ProsusAI/finbert')
        _finbert_model     = AutoModelForSequenceClassification.from_pretrained('ProsusAI/finbert')
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
        _finbert_model = _finbert_model.to(device).eval()
        _FINBERT_AVAILABLE = True
        logger.info(f'FinBERT loaded on {device}')
        return True
    except Exception as e:
        logger.debug(f'FinBERT not available: {e}  (TextBlob fallback active)')
        return False


# ── Keyword lexicons (India-specific trading terms) ───────────────────────────
_BULL_KEYWORDS = {
    # Macro
    'rate cut', 'stimulus', 'growth', 'gdp beat', 'surplus', 'reform',
    'disinvestment', 'boost', 'expansion', 'upturn', 'bullish', 'rally',
    # Market
    'breakout', 'buy', 'long', 'uptrend', 'support', 'positive', 'upgrade',
    'outperform', 'record high', 'gains', 'green', 'rise', 'advancing',
    # FII/DII
    'fii buying', 'dii buying', 'institutional buying', 'net inflow',
    # RBI / Macro Indian
    'rbi repo cut', 'gst collection', 'pmi expansion', 'iip growth',
}
_BEAR_KEYWORDS = {
    # Macro
    'rate hike', 'recession', 'gdp miss', 'deficit', 'contraction',
    'slowdown', 'inflation', 'hawkish', 'tightening', 'downgrade', 'cut',
    # Market
    'breakdown', 'sell', 'short', 'downtrend', 'resistance', 'bearish',
    'underperform', 'profit taking', 'loss', 'red', 'decline', 'weakness',
    'war', 'geopolitical', 'oil spike', 'rupee fall',
    # FII
    'fii selling', 'net outflow', 'capital flight',
    # RBI / Macro Indian
    'rbi hike', 'wpi inflation', 'cpi high', 'trade deficit',
}

_HIGH_IMPACT_KEYWORDS = {
    'rbi', 'federal reserve', 'fed', 'budget', 'election', 'war', 'crisis',
    'crude', 'recession', 'default', 'lockdown', 'pandemic', 'gdp', 'cpi',
    'pmi', 'jobs data', 'nfp', 'fomc', 'mpc', 'rate decision',
}


class TextSentimentExtractor:
    """
    Extracts numeric sentiment features from text news sources.
    Used by FeatureImputer and the daily pre-market scheduler.
    """

    def __init__(self, db=None, use_finbert: bool = False):
        self.db          = db or _db_singleton
        self.use_finbert = use_finbert and _try_load_finbert()

    # ── Public API ─────────────────────────────────────────────────────────────

    def score_text(self, text: str) -> Dict:
        """
        Score a single text string.
        Returns {sentiment_score, impact_score, surprise_score} all in 0-100.
        """
        if not text or not isinstance(text, str):
            return {'sentiment_score': 50.0, 'impact_score': 0.0, 'surprise_score': 0.0}

        text_lower = text.lower()

        if self.use_finbert:
            sentiment_score = self._finbert_score(text)
        else:
            sentiment_score = self._keyword_score(text_lower)

        impact_score   = self._impact_score(text_lower)
        surprise_score = self._surprise_score(text_lower)

        return {
            'sentiment_score': round(sentiment_score, 2),
            'impact_score':    round(impact_score, 2),
            'surprise_score':  round(surprise_score, 2),
        }

    def score_headlines_for_date(self, trade_date: date) -> Dict:
        """
        Aggregate sentiment from all text sources for a trading date.
        Returns dict suitable for updating master_trading_feature_table.
        """
        headlines = self._fetch_headlines(trade_date)
        events    = self._fetch_macro_events(trade_date)
        pre_mkt   = self._fetch_pre_market(trade_date)

        all_texts = [h['text'] for h in headlines + events + pre_mkt if h.get('text')]
        if not all_texts:
            return {}

        scores = [self.score_text(t) for t in all_texts]

        # Weighted average (higher-impact texts get more weight)
        weights      = [max(s['impact_score'] / 100, 0.1) for s in scores]
        total_w      = sum(weights)
        news_sentiment = sum(s['sentiment_score'] * w for s, w in zip(scores, weights)) / total_w
        volatility_impact = max(s['impact_score'] for s in scores) if scores else 0
        macro_impact    = max(
            (s['impact_score'] for s in scores if scores), default=0
        )
        unexpected_news = max(s['surprise_score'] for s in scores) if scores else 0

        return {
            'news_sentiment_score':   round(news_sentiment, 2),
            'volatility_impact_score': round(volatility_impact, 2),
            'macro_event_impact':      round(macro_impact, 2),
            'unexpected_news_impact':  round(unexpected_news, 2),
        }

    def backfill_sentiment_columns(self):
        """
        Update news_sentiment_score and related columns in
        master_trading_feature_table for all historical dates.
        """
        logger.info('TextSentimentExtractor: backfilling sentiment columns …')

        # Get all distinct trading dates in master table
        rows = self.db.execute_query(
            "SELECT DISTINCT DATE(candle_time) AS d "
            "FROM master_trading_feature_table ORDER BY d"
        )
        if not rows:
            logger.warning('No dates in master_trading_feature_table')
            return

        updated = 0
        for row in rows:
            trade_dt = row['d']
            features = self.score_headlines_for_date(trade_dt)
            if not features:
                continue
            try:
                self.db.execute_update("""
                    UPDATE master_trading_feature_table
                    SET
                        news_sentiment_score    = COALESCE(news_sentiment_score, %(ns)s),
                        volatility_impact_score = COALESCE(volatility_impact_score, %(vi)s),
                        macro_event_impact      = COALESCE(macro_event_impact, %(me)s),
                        unexpected_news_impact  = COALESCE(unexpected_news_impact, %(un)s)
                    WHERE DATE(candle_time) = %(dt)s
                """, {
                    'ns': features.get('news_sentiment_score', 50),
                    'vi': features.get('volatility_impact_score', 0),
                    'me': features.get('macro_event_impact', 0),
                    'un': features.get('unexpected_news_impact', 0),
                    'dt': trade_dt,
                })
                updated += 1
            except Exception as e:
                logger.debug(f'Sentiment update {trade_dt}: {e}')

        logger.info(f'TextSentimentExtractor: updated sentiment for {updated} trading days')

    def score_document_file(self, file_path: str) -> float:
        """
        Score a text document (trading book, Zerodha guide, etc.)
        Returns an overall bullish/bearishness score 0-100 representing
        how bullish the document's overall sentiment is.
        Useful for reference, not as a daily trading feature.
        """
        try:
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                text = f.read()[:50000]  # limit to first 50K chars
        except Exception as e:
            logger.error(f'Could not read {file_path}: {e}')
            return 50.0

        # Process in 500-char chunks
        chunks = [text[i:i+500] for i in range(0, len(text), 500)]
        scores = [self.score_text(c)['sentiment_score'] for c in chunks if c.strip()]
        return round(np.mean(scores), 2) if scores else 50.0

    # ── Scoring backends ───────────────────────────────────────────────────────

    def _keyword_score(self, text_lower: str) -> float:
        """Simple keyword-count sentiment (0=very bearish, 100=very bullish)."""
        bull_count = sum(1 for kw in _BULL_KEYWORDS if kw in text_lower)
        bear_count = sum(1 for kw in _BEAR_KEYWORDS if kw in text_lower)
        total      = bull_count + bear_count
        if total == 0:
            return 50.0
        return round((bull_count / total) * 100, 2)

    def _finbert_score(self, text: str) -> float:
        """FinBERT-based sentiment — returns 0-100."""
        import torch
        tokens = _finbert_tokenizer(
            text[:512], return_tensors='pt', truncation=True, padding=True
        )
        device = next(_finbert_model.parameters()).device
        tokens = {k: v.to(device) for k, v in tokens.items()}
        with torch.no_grad():
            logits = _finbert_model(**tokens).logits
            probs  = torch.softmax(logits, dim=1).squeeze().cpu().numpy()
        # FinBERT labels: positive=2, negative=0, neutral=1
        # Convert: score = pos_prob * 100, neutral keeps 50, neg pulls toward 0
        score = float(probs[2]) * 100 + float(probs[1]) * 50
        return round(min(score, 100), 2)

    def _impact_score(self, text_lower: str) -> float:
        """How market-moving is this text? 0-100."""
        count = sum(1 for kw in _HIGH_IMPACT_KEYWORDS if kw in text_lower)
        return round(min(count * 25, 100), 2)

    def _surprise_score(self, text_lower: str) -> float:
        """How unexpected? Triggered by 'unexpected', 'surprise', 'shock', etc."""
        surprise_words = {'unexpected', 'surprise', 'shock', 'sudden', 'abrupt',
                          'flash', 'emergency', 'crisis', 'halt', 'circuit'}
        count = sum(1 for w in surprise_words if w in text_lower)
        return round(min(count * 33, 100), 2)

    # ── DB fetchers ────────────────────────────────────────────────────────────

    def _fetch_headlines(self, trade_date) -> List[Dict]:
        try:
            rows = self.db.execute_query(
                "SELECT headline AS text, impact_level FROM news_and_events "
                "WHERE DATE(event_time) = %s ORDER BY event_time DESC LIMIT 20",
                (trade_date,)
            )
            return [{'text': r.get('text',''), 'impact': r.get('impact_level','LOW')} for r in (rows or [])]
        except Exception:
            return []

    def _fetch_macro_events(self, trade_date) -> List[Dict]:
        try:
            rows = self.db.execute_query(
                "SELECT event_name AS text, impact_level FROM budget_and_macro_events "
                "WHERE event_date = %s",
                (trade_date,)
            )
            return [{'text': r.get('text',''), 'impact': r.get('impact_level','LOW')} for r in (rows or [])]
        except Exception:
            return []

    def _fetch_pre_market(self, trade_date) -> List[Dict]:
        try:
            rows = self.db.execute_query(
                "SELECT predicted_trend AS text FROM pre_market_sentiment "
                "WHERE trade_date = %s LIMIT 1",
                (trade_date,)
            )
            return [{'text': r.get('text',''), 'impact': 'MEDIUM'} for r in (rows or [])]
        except Exception:
            return []


# ── Standalone runner ──────────────────────────────────────────────────────────

if __name__ == '__main__':
    extractor = TextSentimentExtractor()
    logger.info('Running backfill of sentiment columns …')
    extractor.backfill_sentiment_columns()
    logger.info('Done.')

    # Optionally score local documents
    docs_dir = os.path.join(os.path.dirname(__file__), '..', 'data', 'trading_docs')
    if os.path.isdir(docs_dir):
        for fname in os.listdir(docs_dir):
            fpath = os.path.join(docs_dir, fname)
            if os.path.isfile(fpath) and fname.endswith(('.txt', '.md')):
                score = extractor.score_document_file(fpath)
                logger.info(f'{fname}: overall sentiment score = {score}')
