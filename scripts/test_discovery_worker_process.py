"""Offline tests for the isolated one-shot worker configuration and CLI boundary."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.discovery import worker_cli


VALID_ENV = {
    "OPPORTUNITY_DISCOVERY_ENABLED": "true",
    "DISCOVERY_DATABASE_URL": (
        "postgresql+asyncpg://radar_discovery_collector:fake-password@db.example/radar"
    ),
    "DISCOVERY_FINGERPRINT_KEY": "test-fingerprint-key-that-is-at-least-32-chars",
    "DISCOVERY_CONTACT_URL": "https://radar.example/privacy",
}


def expect_config_error(env: dict[str, str], expected_code: str) -> None:
    try:
        worker_cli.load_worker_config(env)
        raise AssertionError(f"expected worker config error: {expected_code}")
    except worker_cli.WorkerConfigError as exc:
        assert exc.code == expected_code
        assert "fake-password" not in str(exc)
        assert "test-fingerprint-key" not in str(exc)


def main() -> None:
    # Importing the process entrypoint must not load the web app's Settings or
    # its .env/main database credentials.
    assert "app.config" not in sys.modules

    config = worker_cli.load_worker_config(VALID_ENV)
    assert config.database_url == VALID_ENV["DISCOVERY_DATABASE_URL"]
    assert config.fingerprint_key == VALID_ENV["DISCOVERY_FINGERPRINT_KEY"]

    expect_config_error(
        {key: value for key, value in VALID_ENV.items() if key != "DISCOVERY_DATABASE_URL"},
        "discovery_worker_configuration_missing",
    )
    expect_config_error(
        {**VALID_ENV, "DATABASE_URL": "postgresql://main-app:secret@db.example/radar"},
        "main_application_secret_present",
    )
    expect_config_error(
        {**VALID_ENV, "SECRET_KEY": "web-session-secret"},
        "main_application_secret_present",
    )
    expect_config_error(
        {**VALID_ENV, "SMTP_PASSWORD": "mail-secret"},
        "main_application_secret_present",
    )
    expect_config_error(
        {**VALID_ENV, "OPPORTUNITY_DISCOVERY_ENABLED": "false"},
        "environment_kill_switch_off",
    )
    expect_config_error(
        {**VALID_ENV, "DISCOVERY_DATABASE_URL": "sqlite+aiosqlite:///main.db"},
        "collector_database_must_be_async_postgresql",
    )
    expect_config_error(
        {**VALID_ENV, "DISCOVERY_DATABASE_URL": VALID_ENV["DISCOVERY_DATABASE_URL"].replace(
            "radar_discovery_collector", "main_app"
        )},
        "collector_database_must_be_async_postgresql",
    )
    expect_config_error(
        {**VALID_ENV, "DISCOVERY_FINGERPRINT_KEY": "short"},
        "fingerprint_key_missing_or_short",
    )
    expect_config_error(
        {**VALID_ENV, "DISCOVERY_CONTACT_URL": "http://radar.example/privacy"},
        "contact_url_must_be_public_https",
    )

    original_run = worker_cli.run_one_shot
    dispatched: list[tuple[int, str]] = []

    async def fake_run_once(run_id: int, worker_config: worker_cli.WorkerConfig):
        dispatched.append((run_id, worker_config.database_url))
        return 0, "completed"

    worker_cli.run_one_shot = fake_run_once
    try:
        output = StringIO()
        with redirect_stdout(output):
            result = worker_cli.main(["--run-id", "7"], environ=VALID_ENV)
        assert result == 0
        assert dispatched == [(7, VALID_ENV["DISCOVERY_DATABASE_URL"])]
        assert output.getvalue().strip() == "Discovery request 7: completed"

        async def fake_no_claim(run_id: int, worker_config: worker_cli.WorkerConfig):
            dispatched.append((run_id, worker_config.database_url))
            return 0, "not_claimable"

        worker_cli.run_one_shot = fake_no_claim
        output = StringIO()
        with redirect_stdout(output):
            result = worker_cli.main(["--run-id", "9"], environ=VALID_ENV)
        assert result == 0
        assert "no queued, unexpired request was claimable; no API request was sent" in output.getvalue()

        worker_cli.run_one_shot = fake_run_once
        dispatched.clear()
        error_output = StringIO()
        with redirect_stderr(error_output):
            result = worker_cli.main(
                ["--run-id", "8"],
                environ={**VALID_ENV, "DATABASE_URL": "postgresql://secret"},
            )
        assert result == 2
        assert dispatched == []
        assert "main_application_secret_present" in error_output.getvalue()
        assert "postgresql://secret" not in error_output.getvalue()

        dispatched.clear()
        with redirect_stderr(StringIO()):
            result = worker_cli.main(["--run-id", "0"], environ=VALID_ENV)
        assert result == 2 and dispatched == []
    finally:
        worker_cli.run_one_shot = original_run

    print("PASS: one-shot worker configuration is isolated, fails closed, and never starts a scheduler or live request.")


if __name__ == "__main__":
    main()
