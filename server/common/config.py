from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    postgres_db: str = 'greenhouse'
    postgres_user: str = 'greenhouse'
    postgres_password: str = ''
    postgres_host: str = 'db'
    bot_token: str = ''
    admin_ids: str = ''
    mqtt_host: str = 'mqtt'
    mqtt_port: int = 1883
    mqtt_backend_password: str = ''
    site_username: str = 'greenhouse'
    site_password: str = ''
    retention_days: int = Field(default=365, ge=1)

    @property
    def database_url(self):
        from sqlalchemy.engine import URL
        return URL.create('postgresql+asyncpg', username=self.postgres_user,
                          password=self.postgres_password, host=self.postgres_host,
                          database=self.postgres_db)

    @property
    def administrators(self):
        return {int(x.strip()) for x in self.admin_ids.split(',') if x.strip()}

settings = Settings()
