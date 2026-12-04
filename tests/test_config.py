from src.config import Settings


def test_defaults_run_without_credentials(monkeypatch):
    for var in ("TRIAGE_LLM_PROVIDER", "TRIAGE_CALENDAR_BACKEND", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    settings = Settings(_env_file=None)
    assert settings.triage_llm_provider == "mock"
    assert settings.triage_calendar_backend == "local"
    assert settings.anthropic_api_key is None


def test_env_example_lists_every_setting():
    with open(".env.example", encoding="utf-8") as fh:
        names = {line.split("=", 1)[0] for line in fh if "=" in line and not line.startswith("#")}
    expected = {name.upper() for name in Settings.model_fields}
    assert expected <= names
