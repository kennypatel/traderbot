"""
News sentiment module.
Connects to NewsAPI (newsapi.org) if an API key is configured.
Falls back to neutral sentiment when the key is absent or the API is
unavailable so the bot continues operating.
"""

from __future__ import annotations

import datetime
from typing import Optional

import config
from src.utils import log

# Optional heavy dependency — guard import so the bot runs without it
try:
    from newsapi import NewsApiClient
    _NEWSAPI_AVAILABLE = True
except ImportError:
    _NEWSAPI_AVAILABLE = False

try:
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
    _VADER_AVAILABLE = True
except ImportError:
    _VADER_AVAILABLE = False


class NewsSentiment:
    NEUTRAL_RESULT = {"compound": 0.0, "label": "neutral", "articles": 0, "blocked": False}

    def __init__(self):
        self._client = None
        self._analyzer = None

        if _NEWSAPI_AVAILABLE and config.NEWS_API_KEY:
            try:
                self._client = NewsApiClient(api_key=config.NEWS_API_KEY)
                log.info("NewsAPI client initialised.")
            except Exception as exc:
                log.warning("NewsAPI init failed: %s — running without news sentiment.", exc)

        if _VADER_AVAILABLE:
            self._analyzer = SentimentIntensityAnalyzer()
            log.info("VADER sentiment analyser loaded.")
        else:
            log.warning("vaderSentiment not installed — sentiment analysis disabled.")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def analyse(self, symbol: str) -> dict:
        """
        Return sentiment dict:
            compound : float  (-1.0 to 1.0)
            label    : str    (positive / neutral / negative)
            articles : int    (number of articles analysed)
            blocked  : bool   (True if sentiment is negative enough to block a trade)
        """
        if self._client is None or self._analyzer is None:
            return self.NEUTRAL_RESULT

        articles = self._fetch_articles(symbol)
        if not articles:
            return self.NEUTRAL_RESULT

        scores = [
            self._analyzer.polarity_scores(
                (a.get("title") or "") + " " + (a.get("description") or "")
            )["compound"]
            for a in articles
        ]
        compound = sum(scores) / len(scores)
        label    = self._label(compound)
        blocked  = compound < config.NEWS_NEGATIVE_THRESHOLD

        log.debug(
            "Sentiment %s | compound=%.3f label=%s articles=%d blocked=%s",
            symbol, compound, label, len(scores), blocked,
        )
        return {
            "compound": round(compound, 4),
            "label":    label,
            "articles": len(scores),
            "blocked":  blocked,
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _fetch_articles(self, symbol: str) -> list[dict]:
        try:
            from_dt = (
                datetime.datetime.utcnow()
                - datetime.timedelta(hours=config.NEWS_LOOKBACK_HOURS)
            ).strftime("%Y-%m-%dT%H:%M:%S")

            resp = self._client.get_everything(
                q=symbol,
                from_param=from_dt,
                language="en",
                sort_by="relevancy",
                page_size=config.NEWS_MAX_ARTICLES,
            )
            return resp.get("articles", [])
        except Exception as exc:
            log.warning("NewsAPI fetch error (%s): %s", symbol, exc)
            return []

    @staticmethod
    def _label(compound: float) -> str:
        if compound >= 0.05:
            return "positive"
        if compound <= -0.05:
            return "negative"
        return "neutral"
