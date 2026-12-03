import { createContext, useContext } from "react";

import type { User } from "./api";

export interface AppContextValue {
  currentUser: User | null;
}

export const AppContext = createContext<AppContextValue>({
  currentUser: null,
});

export function useApp(): AppContextValue {
  return useContext(AppContext);
}
