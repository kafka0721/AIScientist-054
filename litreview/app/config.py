"""系统配置：兼容 PostgreSQL / Redis / Celery 与本地开发零依赖降级。"""

from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

_APP_ROOT = Path(__file__).resolve().parent.parent
_REPO_ROOT = _APP_ROOT.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_APP_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "科技文献检索与综述线索生成系统 (AIScientist-054)"
    app_version: str = "1.0.0"
    api_prefix: str = "/api"

    # 生产环境使用 PostgreSQL: postgresql+psycopg://litreview:litreview_password@127.0.0.1:5432/litreview054
    database_url: str = f"sqlite:///{(_APP_ROOT / 'storage' / 'litreview054.db').as_posix()}"

    # Redis & Celery 配置
    redis_url: str = "redis://127.0.0.1:6379/0"
    celery_broker_url: str = "redis://127.0.0.1:6379/1"
    celery_result_backend: str = "redis://127.0.0.1:6379/2"
    celery_always_eager: bool = False

    # 安全与鉴权
    jwt_secret: str = "aiscientist-054-litreview-jwt-secret-change-in-prod"
    jwt_algorithm: str = "HS256"
    jwt_expire_hours: int = 24

    # 存储目录
    storage_dir: Path = _APP_ROOT / "storage"
    upload_dir: Path = _APP_ROOT / "storage" / "uploads"
    whoosh_index_dir: Path = _APP_ROOT / "storage" / "whoosh_index"
    export_dir: Path = _APP_ROOT / "storage" / "exports"

    # 并发与调度参数
    parse_thread_workers: int = 8
    search_process_workers: int = 4
    tag_overdue_days: int = 7
    sync_interval_minutes: int = 5
    cache_ttl_seconds: int = 120

    # AIScientist 魔改引擎桥接
    aiscientist_repo_root: Path = _REPO_ROOT
    aiscientist_api_url: str = "http://127.0.0.1:6174"
    aiscientist_timeout_seconds: float = 90.0

    def ensure_dirs(self) -> None:
        for folder in (
            self.storage_dir,
            self.upload_dir,
            self.whoosh_index_dir,
            self.export_dir,
        ):
            folder.mkdir(parents=True, exist_ok=True)


settings = Settings()
settings.ensure_dirs()
