from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read from environment variables or backend/.env (see .env.example). No secret has a default."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Required. No default so credentials never live in source code (set it in backend/.env).
    database_url: str

    # ---- MQTT (the backend's own connection to the broker) ----
    mqtt_enabled: bool = True
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str | None = None
    mqtt_password: str | None = None
    # Use system trust roots when no CA file is provided. Never disable hostname verification.
    mqtt_tls_enabled: bool = False
    mqtt_tls_ca_file: str | None = None
    mqtt_env: str = "dev"  # topic segment: agritwin/{mqtt_env}/devices/+/telemetry
    mqtt_client_id: str = "agritwin-backend"
    # Publish the application-level ack (agritwin/{env}/devices/{id}/ack) after each stored message.
    mqtt_ack_enabled: bool = True

    # ---- what a field node is told during provisioning (no secret here) ----
    # Address of the broker as seen from the plot network (normally the Home Server's VPN address).
    device_mqtt_host: str | None = None
    device_mqtt_port: int = 8883
    device_mqtt_tls: bool = True

    # A device is "offline" when nothing was received for this many seconds.
    device_offline_after_seconds: int = 180

    # Development only: messages with source "simulator"/"test" from unknown device ids register a
    # simulated device automatically (the old behaviour). Field devices (source "device") never do.
    allow_simulated_autoregister: bool = True
    # Development only: let every signed-in user read simulated devices that nobody owns.
    share_unowned_simulated_devices: bool = False

    # ---- accounts ----
    session_ttl_hours: int = 168
    claim_max_failed_attempts: int = 5
    claim_lockout_minutes: int = 15

    # ---- cameras and video ----
    # JSON file with camera credentials, outside Git (see app/camera_secrets.py).
    camera_secrets_file: str = "secrets/camera_credentials.json"
    camera_timeout_seconds: float = 4.0
    # Media server (MediaMTX) as seen by the app; empty = live video not configured.
    media_webrtc_base_url: str | None = None
    media_hls_base_url: str | None = None
    # HMAC key for short-lived playback tokens; empty = live video disabled.
    media_token_secret: str | None = None
    media_token_ttl_seconds: int = 300

    cors_allow_origins: str = "*"  # comma separated; "*" is for local development only


@lru_cache
def get_settings() -> Settings:
    return Settings()
