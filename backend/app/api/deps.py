import logging
from functools import lru_cache

from app.clients.gemini import GeminiEvidenceSelector

from app.clients.law import LawApiClient
from app.clients.public_data import PublicDataClient
from app.core.config import get_settings
from app.services.analysis_engine import AnalysisEngine
from app.services.analysis_store import AnalysisStore
from app.services.reminders import ReminderStore


def get_law_client() -> LawApiClient:
    return LawApiClient(get_settings())


def get_public_data_client() -> PublicDataClient:
    return PublicDataClient(get_settings())


@lru_cache
def get_analysis_engine() -> AnalysisEngine:
    settings = get_settings()
    key = (settings.gemini_api_key.get_secret_value() or settings.llm_api_key.get_secret_value()).strip()
    model = settings.gemini_model.strip()
    selector = None
    if key and model:
        try:
            selector = GeminiEvidenceSelector(key, model, settings.gemini_timeout)
        except ValueError:
            logging.getLogger(__name__).warning("Gemini evidence selection disabled: invalid model ID")
    return AnalysisEngine.from_document_modules(
        select_explanation=selector, search_mode=settings.rag_search_mode,
        compose=selector.compose if selector else None,
    )


@lru_cache
def get_analysis_store() -> AnalysisStore:
    return AnalysisStore(get_settings().database_path)


@lru_cache
def get_reminder_store() -> ReminderStore:
    return ReminderStore(get_settings().database_path)
