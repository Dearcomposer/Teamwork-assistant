import { createContext, ReactNode, useContext, useEffect, useState } from "react";

import { api, AUTH_EXPIRED_EVENT, AuthResponse, clearToken, getToken, setToken, User } from "./api";

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (name: string, email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshMe: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    const bootstrap = async () => {
      if (!getToken()) {
        setLoading(false);
        return;
      }
      try {
        const me = await api.me();
        if (!cancelled) setUser(me);
      } catch {
        if (!cancelled) {
          clearToken();
          setUser(null);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const onExpired = () => setUser(null);
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, []);

  const applyAuth = (response: AuthResponse) => {
    setToken(response.access_token);
    setUser(response.user);
  };

  const login = async (email: string, password: string) => {
    applyAuth(await api.login(email, password));
  };

  const register = async (name: string, email: string, password: string) => {
    applyAuth(await api.register(name, email, password));
  };

  const logout = async () => {
    try {
      await api.logout();
    } catch {
      // token 可能已过期，忽略服务端错误
    }
    clearToken();
    setUser(null);
  };

  const refreshMe = async () => {
    if (!getToken()) return;
    try {
      const me = await api.me();
      setUser(me);
    } catch {
      // 刷新失败不强制登出
    }
  };

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout, refreshMe }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth 必须在 AuthProvider 内使用");
  return value;
}
