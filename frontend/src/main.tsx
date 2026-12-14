import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";
import { canonicalEntry } from "./entry";

const secureEntry = canonicalEntry(window.location.href);
if (secureEntry) window.location.replace(secureEntry);
else
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
