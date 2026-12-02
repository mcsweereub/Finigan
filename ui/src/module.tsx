// The hub contract: a hub imports { FiniganModule, manifest } and renders the component.
import "./styles.css";
import { useMemo, type CSSProperties } from "react";
import { App } from "./App";
import { ApiContext, createApi } from "./api";
import { hubVars, type ThemePackage } from "./theme";

export interface HubModuleProps {
  /** Base URL of this app's backend, e.g. http://127.0.0.1:51234 ("" = same origin). */
  apiBase: string;
  /** Session token the backend was started with (sent as X-Hub-Token). */
  token?: string;
  /** A theme package chosen by the hub (the shared hub theme). Omitted: Finigan's own look. */
  themePackage?: ThemePackage;
  /** "light" | "dark" without a theme package; follows the OS when both are omitted. */
  theme?: "light" | "dark";
  /** Lets the hub open another app's view, e.g. navigate("dealer", "/watches"). */
  navigate?: (appId: string, path: string) => void;
  /** View to open first, e.g. "forecast" (unknown names are ignored). */
  initialView?: string;
}

export const manifest = { id: "finigan", name: "Finigan", icon: "wallet" } as const;

export function FiniganModule({ apiBase, token, themePackage, theme, navigate, initialView }: HubModuleProps) {
  const api = useMemo(() => createApi(apiBase, token), [apiBase, token]);
  const vars = useMemo<CSSProperties | undefined>(() => (themePackage ? hubVars(themePackage) : undefined), [themePackage]);
  return (
    <ApiContext.Provider value={api}>
      {/* All styles are scoped under .fin so the module can't restyle the hub. */}
      <div className="fin" data-theme={themePackage?.mode ?? theme} style={vars}>
        <App navigate={navigate} initialView={initialView} />
      </div>
    </ApiContext.Provider>
  );
}
