"""Phase 2 compatibility smoke check: do all agent frameworks import together,
and do the specific integration classes we plan to use exist?"""
import importlib
import sys
from importlib.metadata import version

CHECKS = [
    ("fastapi", "FastAPI"),
    ("langchain_openai", "ChatOpenAI"),
    ("langgraph.graph", "StateGraph"),
    ("langgraph.types", "interrupt"),
    ("langgraph.checkpoint.postgres.aio", "AsyncPostgresSaver"),
    ("google.adk.agents", "LlmAgent"),
    ("google.adk.runners", "Runner"),
    ("google.adk.sessions", "InMemorySessionService"),
    ("google.adk.models.lite_llm", "LiteLlm"),
    ("litellm", "acompletion"),
    ("arq", "create_pool"),
    ("argon2", "PasswordHasher"),
    ("langsmith", "Client"),
]

failed = 0
for module, attr in CHECKS:
    try:
        mod = importlib.import_module(module)
        getattr(mod, attr)
        print(f"OK    {module}.{attr}")
    except Exception as exc:  # noqa: BLE001  deliberate: report every failure, never swallow silently
        failed += 1
        print(f"FAIL  {module}.{attr}: {type(exc).__name__}: {exc}")

print()
for pkg in ["fastapi", "pydantic", "langchain", "langgraph", "google-adk",
            "litellm", "openai", "langchain-openai", "sqlalchemy"]:
    print(f"{pkg}=={version(pkg)}")
sys.exit(1 if failed else 0)
