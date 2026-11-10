import { useEffect } from "react";
import { parseJsonl } from "./events/types";
import { Office } from "./scene/Office";
import { URL_FLAGS } from "./store/settings";
import { QualityToggle } from "./ui/QualityToggle";
import { useOffice } from "./store/agents";

/** Jobs delivered before this one (mock, until the server keeps the history). */
const MOCK_DELIVERED_BEFORE = 3;

export function App() {
  usePreviewState();
  return (
    <main className="app">
      <Office />
      {!URL_FLAGS.shot && <QualityToggle />}
    </main>
  );
}

/**
 * Dev aid: `?preview=<seq>` applies the demo events up to that seq instantly, to look at the
 * office in a given state (e.g. `?preview=41`, Radu waiting at „Biroul tău”).
 */
function usePreviewState() {
  useEffect(() => {
    const office = useOffice.getState();
    office.reset();
    useOffice.setState({ delivered: MOCK_DELIVERED_BEFORE });
    const upTo = Number(new URLSearchParams(window.location.search).get("preview"));
    if (!Number.isFinite(upTo) || upTo <= 0) return;
    let cancelled = false;
    fetch(`${import.meta.env.BASE_URL}demo-events.jsonl`)
      .then((r) => r.text())
      .then((text) => {
        if (!cancelled) useOffice.getState().applyMany(parseJsonl(text).filter((e) => e.seq <= upTo));
      });
    return () => {
      cancelled = true;
    };
  }, []);
}
