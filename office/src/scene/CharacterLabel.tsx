// The label above a character's head: „Nume · pas”, the message bubble, the progress bar and a
// sticky "!" for warnings (yellow) and errors (red). DOM over the canvas, via drei's <Html>.
import { Html } from "@react-three/drei";
import { useEffect, useState } from "react";
import { labelFor, type CharacterId } from "../layout";
import { useOffice, type Bubble } from "../store/agents";
import { URL_FLAGS } from "../store/settings";

/** How long a bubble stays up (ms). Logs are short-lived (docs/EVENTS.md: 3 s). */
const BUBBLE_MS: Record<Bubble["tone"], number> = { log: 3000, info: 4000, done: 4000, warning: 6000, error: 6000 };

function useVisibleBubble(bubble: Bubble | null): Bubble | null {
  const [shown, setShown] = useState<Bubble | null>(bubble);
  useEffect(() => {
    setShown(bubble);
    // screenshots keep the bubble: the page renders slowly and must not lose it mid-capture
    if (!bubble || URL_FLAGS.shot) return;
    const t = setTimeout(() => setShown(null), BUBBLE_MS[bubble.tone]);
    return () => clearTimeout(t);
  }, [bubble?.seq]); // eslint-disable-line react-hooks/exhaustive-deps
  return shown;
}

export function CharacterLabel({ id, height }: { id: CharacterId; height: number }) {
  const c = useOffice((s) => s.characters[id]);
  const bubble = useVisibleBubble(c.bubble);
  const showProgress = c.status === "working" && c.progress != null;
  return (
    <Html position={[0, height, 0]} center zIndexRange={[20, 10]} className="char-label-anchor">
      <div className="char-label">
        {bubble && <div className={`char-bubble tone-${bubble.tone}`}>{bubble.text}</div>}
        <div className="char-name">
          {c.alert && <span className={`char-alert alert-${c.alert}`}>!</span>}
          {labelFor(id, c.activeAgent)}
          {c.status === "done" && <span className="char-check">✓</span>}
        </div>
        {showProgress && (
          <div className="char-progress" aria-label="progres">
            <div style={{ width: `${Math.round((c.progress ?? 0) * 100)}%` }} />
          </div>
        )}
      </div>
    </Html>
  );
}
