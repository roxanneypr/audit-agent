"""Embedding function selection for Chroma."""

from chromadb.api.types import EmbeddingFunction
from chromadb.utils import embedding_functions

from audit_agent.config import Settings


def get_embedding_function(settings: Settings) -> EmbeddingFunction:
    if settings.embedding_provider == "openai":
        if settings.openai_api_key is None:
            raise RuntimeError("AUDIT_EMBEDDING_PROVIDER=openai requires OPENAI_API_KEY.")
        return embedding_functions.OpenAIEmbeddingFunction(
            api_key=settings.openai_api_key.get_secret_value(),
            model_name=settings.openai_embedding_model,
        )
    # Local all-MiniLM-L6-v2 via ONNX; downloaded once on first use.
    return embedding_functions.DefaultEmbeddingFunction()
