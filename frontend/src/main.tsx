import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { followLinksHere } from "./Master";
import { labelTablesOnPhones } from "./PhoneTables";
import { sumsInNumberBoxes } from "./Calc";
import { reloadWhenFilesGone } from "./NewVersion";

reloadWhenFilesGone();

followLinksHere();
labelTablesOnPhones();
sumsInNumberBoxes();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
