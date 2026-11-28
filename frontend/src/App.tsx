import { useCallback, useEffect, useState } from "react";
import { Link, NavLink, Route, Routes } from "react-router-dom";
import { api, loadAuth, post, saveAuth } from "./api";
import type { AuthState, Meta } from "./types";
import { ROUND_STATUS, TEAM_MATCH_STATUS } from "./ui";
import RegisterPage from "./pages/RegisterPage";
import PairingPage from "./pages/PairingPage";
import GamesPage from "./pages/GamesPage";
import ConfirmPage from "./pages/ConfirmPage";
import StandingsPage from "./pages/StandingsPage";
import TeamPage from "./pages/TeamPage";
import TeamStandingsPage from "./pages/TeamStandingsPage";

function LoginBox({ onLogin }: { onLogin: (a: AuthState) => void }) {
  const [username, setUsername] = useState("chief");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      const r = await post<{ token: string; role: string; name: string; team_id: number | null }>(
        "/auth/login",
        { username, password },
      );
      const auth = { token: r.token, role: r.role, name: r.name, team_id: r.team_id };
      saveAuth(auth);
      onLogin(auth);
    } catch (err) {
      setError(err instanceof Error ? err.message : "登录失败");
    }
  };
  return (
    <form className="login-box" onSubmit={submit}>
      <select value={username} onChange={(e) => setUsername(e.target.value)}>
        <option value="chief">chief（裁判长）</option>
        <option value="ref1">ref1（裁判）</option>
        <option value="ref2">ref2（裁判）</option>
        <option value="bluecap">bluecap（蓝队队长）</option>
        <option value="redcap">redcap（红队队长）</option>
      </select>
      <input
        type="password"
        placeholder="密码"
        value={password}
        onChange={(e) => setPassword(e.target.value)}
      />
      <button type="submit">登录</button>
      {error && <span className="error-text">{error}</span>}
    </form>
  );
}

function roleLabel(role: string): string {
  if (role === "chief") return "裁判长";
  if (role === "referee") return "裁判";
  if (role === "captain") return "队长";
  return role;
}

export default function App() {
  const [auth, setAuth] = useState<AuthState | null>(loadAuth());
  const [meta, setMeta] = useState<Meta | null>(null);

  const refreshMeta = useCallback(() => {
    api<Meta>("/meta").then(setMeta).catch(() => undefined);
  }, []);

  useEffect(() => {
    refreshMeta();
    const timer = setInterval(refreshMeta, 5000);
    return () => clearInterval(timer);
  }, [refreshMeta]);

  const logout = () => {
    saveAuth(null);
    setAuth(null);
  };

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <Link to="/">积分赛编排与裁判平台</Link>
          <span className="fictional">人物与赛规均为虚构</span>
        </div>
        <nav>
          <NavLink to="/register">登记</NavLink>
          <NavLink to="/pairing">编排</NavLink>
          <NavLink to="/games">开结赛</NavLink>
          <NavLink to="/team">团体轮</NavLink>
          <NavLink to="/confirm">选手确认</NavLink>
          <NavLink to="/standings">积分榜</NavLink>
          <NavLink to="/team-standings">团体分</NavLink>
        </nav>
        <div className="auth-area">
          {auth ? (
            <>
              <span className="user-chip">
                {auth.name}（{roleLabel(auth.role)}）
              </span>
              <button onClick={logout}>退出</button>
            </>
          ) : (
            <LoginBox onLogin={setAuth} />
          )}
        </div>
      </header>
      {meta && (
        <div className="meta-bar">
          <span>{meta.tournament.name}</span>
          {meta.round && (
            <span className={`round-chip status-${meta.round.status}`}>
              个人赛 第{meta.round.number}轮 · {ROUND_STATUS[meta.round.status] || meta.round.status}
              {meta.round.status === "published" &&
                ` · 已确认 ${meta.current_round_games.confirmed}/${meta.current_round_games.total} 局`}
            </span>
          )}
          {meta.team_match && (
            <span className="round-chip status-team">
              团体 第{meta.team_match.number}场 · {TEAM_MATCH_STATUS[meta.team_match.status] || meta.team_match.status}
            </span>
          )}
          <span>注册选手 {meta.players} 人</span>
        </div>
      )}
      <main>
        <Routes>
          <Route path="/" element={<StandingsPage />} />
          <Route path="/register" element={<RegisterPage auth={auth} onChanged={refreshMeta} />} />
          <Route path="/pairing" element={<PairingPage auth={auth} onChanged={refreshMeta} />} />
          <Route path="/games" element={<GamesPage auth={auth} onChanged={refreshMeta} />} />
          <Route path="/team" element={<TeamPage auth={auth} onChanged={refreshMeta} />} />
          <Route path="/confirm" element={<ConfirmPage />} />
          <Route path="/standings" element={<StandingsPage />} />
          <Route path="/team-standings" element={<TeamStandingsPage />} />
        </Routes>
      </main>
      <footer className="footer">
        虚构演示系统 · 胜 1 分 / 和 0.5 分 / 负 0 分 · 名次按确认积分降序、同分按种子号升序
      </footer>
    </div>
  );
}
