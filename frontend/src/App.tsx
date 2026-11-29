import { useCallback, useEffect, useState } from "react";
import { BookOpen, History, House, Keyboard, Mic, Users } from "lucide-react";
import { Brand, Toast } from "./components/common";
import Dashboard from "./views/Dashboard";
import Assistant from "./views/Assistant";
import Customers from "./views/Customers";
import Transactions from "./views/Transactions";

import { navigate, parseHash, type Route } from "./lib/nav";

const NAV = [
  { route: "home" as Route, label: "Dashboard", icon: House },
  { route: "speak" as Route, label: "Voice assistant", icon: Mic },
  { route: "khata" as Route, label: "Customers / Khata", icon: Users },
  { route: "history" as Route, label: "Transactions", icon: History },
];

const todayLabel = () =>
  new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long", timeZone: "Asia/Kolkata" }).format(new Date());

function NavBtn({ route, current, icon: Icon, label }: { route: Route; current: Route; icon: typeof House; label: string }) {
  return (
    <button className="navbtn" aria-current={current === route ? "page" : undefined} onClick={() => navigate(route)}>
      <Icon size={22} />
      {label}
    </button>
  );
}

export default function App() {
  const [{ route, param }, setLoc] = useState(parseHash);
  const [toast, setToast] = useState<string | null>(null);
  const [version, setVersion] = useState(0); // bump to refresh data views after a write

  useEffect(() => {
    const on = () => setLoc(parseHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  useEffect(() => {
    const titles: Record<Route, string> = { home: "Dashboard", speak: "Speak", khata: "Khata", history: "Transactions" };
    document.title = `${titles[route]} · BahiCheck`;
    window.scrollTo?.(0, 0);
  }, [route]);

  const notify = useCallback((m: string) => setToast(m), []);
  const changed = useCallback(() => setVersion((v) => v + 1), []);
  const clearToast = useCallback(() => setToast(null), []);

  return (
    <div className="app">
      <aside className="sidebar" aria-label="Main navigation">
        <Brand />
        {NAV.map((n) => (
          <button key={n.route} className="sidelink" aria-current={route === n.route ? "page" : undefined} onClick={() => navigate(n.route)}>
            <n.icon size={19} /> {n.label}
          </button>
        ))}
        <button className="btn btn-primary sidecta" onClick={() => navigate("speak")}>
          <Mic size={18} /> Speak an entry
        </button>
        <div className="side-foot">
          <BookOpen size={14} style={{ verticalAlign: "-2px" }} /> Your data is stored on this BahiCheck server only. Prototype for Build for Bharat.
        </div>
      </aside>

      <main className="main" id="main">
        <header className="topbar">
          <Brand />
          <div className="topbar-date">{todayLabel()}</div>
        </header>
        {route === "home" && <Dashboard version={version} onChanged={changed} notify={notify} />}
        {route === "speak" && <Assistant key={param ?? "voice"} startTyping={param === "type"} onSaved={changed} notify={notify} />}
        {route === "khata" && <Customers version={version} customerId={param ? Number(param) : null} />}
        {route === "history" && <Transactions version={version} onChanged={changed} notify={notify} />}
      </main>

      <nav className="bottomnav" aria-label="Main navigation">
        <NavBtn route="home" current={route} icon={House} label="Home" />
        <NavBtn route="khata" current={route} icon={Users} label="Khata" />
        <button className="navmic" aria-label="Voice assistant" aria-current={route === "speak" && param !== "type" ? "page" : undefined} onClick={() => navigate("speak")}>
          <Mic size={26} />
        </button>
        <NavBtn route="history" current={route} icon={History} label="History" />
        <button className="navbtn" aria-current={route === "speak" && param === "type" ? "page" : undefined} onClick={() => navigate("speak", "type")}>
          <Keyboard size={22} />
          Type
        </button>
      </nav>
      <Toast message={toast} onDone={clearToast} />
    </div>
  );
}
