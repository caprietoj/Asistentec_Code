import "@fontsource-variable/atkinson-hyperlegible-next";
import "@fontsource-variable/baloo-2";
import { createRoot } from "react-dom/client";
import "./phone"; // antes que nada: en el móvil crea el puente que usan los demás
import App from "./App";
import { PORTRAIT } from "./Figure";
import Panel from "./Panel";
import { StoreProvider } from "./store";
import "./theme.css";
import "./styles.css";
import "./stage.css";
import "./phone.css";

document.documentElement.dataset.theme = localStorage.getItem("theme") ?? "noche";

const known = PORTRAIT[localStorage.getItem("character") as keyof typeof PORTRAIT];

createRoot(document.getElementById("root")!).render(location.hash.startsWith("#panel") ? <Panel portrait={known} name={localStorage.getItem("name") ?? "Asistentec"} /> : (
  <StoreProvider
    waiting={(error) => (
      <div className="boot">
        {error ? (
          <div role="alert">
            <h1>No se pudo arrancar</h1>
            <p>{error}</p>
          </div>
        ) : (
          <>
            {known && <img src={known} alt="" />}
            <p>Preparando el asistente…</p>
          </>
        )}
      </div>
    )}
  >
    <App />
  </StoreProvider>
));
