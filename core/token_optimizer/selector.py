"""Model selection based on task, availability, cost and capabilities.

Selects the best provider/model for a given task using the existing provider
registry (capabilities, free_tier, privacy, rate limits) and router
availability. Prefers free/local providers unless the task or user config
requires a paid/cloud provider.

No network calls: reads registry metadata and router status only.
"""

from __future__ import annotations

import logging

from providers.llm import get_router, provider_status

logger = logging.getLogger("ash.token_optimizer.selector")

# Task -> required capabilities and cost preference.
TASK_POLICIES = {
    "chat": {"capabilities": ("chat",), "prefer_free": True,
             "prefer_local": False},
    "code": {"capabilities": ("chat", "system_prompt"), "prefer_free": True,
             "prefer_local": False},
    "summary": {"capabilities": ("chat",), "prefer_free": True,
                "prefer_local": False},
    "embedding": {"capabilities": ("chat",), "prefer_free": True,
                  "prefer_local": True},
    "local_only": {"capabilities": ("chat",), "prefer_free": True,
                   "prefer_local": True},
}

# Estimated relative cost per 1K tokens (informational; not a billing claim).
# Used only to rank among eligible providers.
ESTIMATED_COST_PER_1K = {
    "gemini": 0.0,
    "groq": 0.0,
    "cloudflare-workers-ai": 0.0,
    "openrouter": 0.0,
    "sambanova": 0.0,
    "ollama": 0.0,
    "llama-cpp": 0.0,
    "openai": 1.50,
    "anthropic": 0.80,
    "perplexity": 1.00,
    "deepseek": 0.50,
}


def task_policy(task_type):
    return TASK_POLICIES.get(task_type, TASK_POLICIES["chat"])


class ModelSelector:
    """Select a provider/model for a task.

    ``select(task_type, preferred_provider=None, require_local=False)``
    returns (provider_id, model, reason) or raises SelectionError when nothing
    is eligible.
    """

    def __init__(self, router=None):
        self._router = router or get_router()

    def available_providers(self, required_capabilities=None):
        return self._router.available(required_capabilities)

    def select(self, task_type="chat", preferred_provider=None,
               require_local=False):
        policy = task_policy(task_type)
        caps = policy["capabilities"]
        candidates = self.available_providers(required_capabilities=caps)
        if not candidates:
            raise SelectionError(
                f"No eligible providers for task '{task_type}' "
                f"(capabilities: {caps}).")

        if require_local:
            local = [n for n in candidates
                     if self._router._privacy(n) == "local"]
            if not local:
                # Fail closed: a privacy request must never silently go to a
                # hosted provider when no local one is available.
                raise SelectionError(
                    "No local provider is available for this request; start "
                    "Ollama or llama.cpp, or allow a hosted provider.")
            candidates = local

        # If a specific provider was requested and is eligible, prefer it.
        if preferred_provider and preferred_provider in candidates:
            candidates.remove(preferred_provider)
            candidates.insert(0, preferred_provider)

        # Rank: local first (when preferred), then free, then estimated cost,
        # then router order (which already factors priority + latency).
        def rank(name):
            info = self._router._info(name)
            local = 1 if (info and info.privacy == "local") else 0
            free = 1 if info and info.free_tier is True else 0
            cost = ESTIMATED_COST_PER_1K.get(name, 1.0)
            local_pref = 1 if (require_local or policy["prefer_local"]
                               and local) else 0
            return (-local_pref, -free, cost)

        chosen = sorted(candidates, key=rank)[0]
        info = self._router._info(chosen)
        model = None
        if info and info.models:
            model = info.models[0]
        reason = (f"selected for {task_type}: "
                  f"{'local/' if self._router._privacy(chosen) == 'local' else ''}"
                  f"{'free' if (info and info.free_tier is True) else 'paid'}")
        return chosen, model, reason

    def status_for(self, provider_id):
        statuses = provider_status()
        return statuses.get(provider_id, {})


class SelectionError(Exception):
    pass


def select_model_for(task_type="chat", preferred_provider=None,
                     require_local=False):
    return ModelSelector().select(task_type, preferred_provider,
                                  require_local)
