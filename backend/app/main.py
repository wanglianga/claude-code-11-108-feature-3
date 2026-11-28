from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .db import engine
from .models import Base
from .routers import auth, games, meta, players, rounds, standings, team
from .seed import seed

app = FastAPI(
    title="积分赛编排与裁判平台（虚构演示）",
    description="人物、俱乐部与赛规均为虚构；提供个人赛登记、编排、开结赛、"
                "选手确认与积分榜接口，以及独立的团体轮（名单/披露协议/逐台/整队结果）接口。",
    version="1.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(players.router)
app.include_router(rounds.router)
app.include_router(games.router)
app.include_router(standings.router)
app.include_router(team.router)
app.include_router(meta.router)


@app.on_event("startup")
def startup() -> None:
    Base.metadata.create_all(engine)
    from .db import SessionLocal
    from .models import User

    db = SessionLocal()
    try:
        if db.query(User).count() == 0:
            seed(db)
    finally:
        db.close()


@app.get("/api/health")
def health():
    return {"ok": True}
