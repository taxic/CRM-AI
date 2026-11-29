"""Model runtime abstraction.

Application code asks for a provider via `get_model_provider()` and a model
via a *role* (chat, extraction, embedding). It never imports Ollama-specific
code directly, so providers and models can change without touching business
logic.
"""
