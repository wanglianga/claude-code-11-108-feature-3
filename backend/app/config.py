import os

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql+psycopg2://ccdev:ccdev@127.0.0.1:5432/ccdev"
)
JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "720"))
