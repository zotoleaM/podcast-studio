import { useSettings } from "../store/settings";
import type { Quality } from "../theme";

const LABELS: Record<Quality, string> = { low: "Rapid", high: "Frumos" };

/** Quality switch: "Rapid" turns off shadows, ambient occlusion and post-processing. */
export function QualityToggle() {
  const quality = useSettings((s) => s.quality);
  const setQuality = useSettings((s) => s.setQuality);
  return (
    <div className="quality-toggle" role="radiogroup" aria-label="Calitate grafică">
      <span className="quality-toggle__label">Calitate</span>
      {(Object.keys(LABELS) as Quality[]).map((q) => (
        <button
          key={q}
          type="button"
          role="radio"
          aria-checked={quality === q}
          className={quality === q ? "is-on" : ""}
          onClick={() => setQuality(q)}
          title={q === "low" ? "Fără umbre, AO și post-procesare (pentru laptopuri lente)" : "Umbre moi, AO, bloom"}
        >
          {LABELS[q]}
        </button>
      ))}
    </div>
  );
}
