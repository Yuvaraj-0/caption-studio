"use client";
import { useRef, useState } from "react";
import fonts from "@shared/fonts.json";
import type { CaptionSettings } from "@shared/types";
import { loadFonts } from "@/lib/fonts.mjs";

export type CustomFont = {
  family: string;
  label: string;
  weight: number;
  variable: string | null;
  tamil: boolean;
  format: string;
};
const families = [...new Set(fonts.map((f) => f.family))].sort();
const tamil = new Set(fonts.filter((f) => /-tamil-\d+-normal/.test(f.file)).map((f) => f.family));
const system = ["Arial", "Arial Rounded MT Bold", "Georgia", "Helvetica Neue", "Tamil Sangam MN", "Tamil MN"];
const groups = [
  { label: "Tamil + English", items: families.filter((f) => tamil.has(f)) },
  { label: "Tanglish & English", items: families.filter((f) => !tamil.has(f)) },
  { label: "System fonts", items: system },
];
type Props = {
  settings: CaptionSettings;
  customFonts: CustomFont[];
  change: (style: Partial<CaptionSettings>) => void;
};

export function FontPicker({ settings, customFonts, change }: Props) {
  const [library, setLibrary] = useState(customFonts);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const current = useRef(change);
  current.current = change;
  const font = settings.font;
  const selected = library.find((f) => f.family === font);
  const missing = font.startsWith("CCFont_") && !selected;
  const sample = settings.language_mode === "tamil" ? "அ" : "Aa";
  function choose(family: string, face?: CustomFont) {
    setError("");
    current.current({ font: family, ...(face && !face.variable ? { weight: face.weight } : {}) });
  }
  async function upload(file: File) {
    setBusy(true);
    setError("");
    try {
      if (!/\.(ttf|otf|woff2?)$/i.test(file.name)) throw Error("Choose a TTF, OTF, WOFF or WOFF2 file.");
      if (file.size > 8 * 1024 * 1024) throw Error("Choose a font up to 8 MB.");
      // Confirm that this browser can shape the font before saving it locally.
      try {
        await new FontFace("CaptionFontCheck", await file.arrayBuffer()).load();
      } catch {
        throw Error("This font cannot be opened. Try another font file.");
      }
      const body = new FormData();
      body.append("file", file);
      const r = await fetch("/api/fonts", { method: "POST", body });
      if (!r.ok) throw Error((await r.json().catch(() => null))?.detail || "Could not add this font.");
      const face: CustomFont = await r.json();
      if (!library.some((f) => f.family === face.family)) {
        await loadFonts([face]);
        setLibrary((old) => [face, ...old]);
      }
      choose(face.family, face);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="fontPicker">
      <div className="fontRow">
        <label className="fontChoice">
          <span
            aria-hidden="true"
            style={{ fontFamily: '"' + font + '","Noto Sans Tamil",sans-serif', fontWeight: settings.weight }}
          >
            {sample}
          </span>
          <select
            aria-label="Font"
            value={font}
            disabled={busy}
            onChange={(e) =>
              choose(
                e.target.value,
                library.find((f) => f.family === e.target.value),
              )
            }
          >
            {missing && <option value={font}>Missing font</option>}
            {!missing && !selected && !families.includes(font) && !system.includes(font) && (
              <option value={font}>{font}</option>
            )}
            {library.length > 0 && (
              <optgroup label="My fonts">
                {library.map((face) => (
                  <option key={face.family} value={face.family}>
                    {face.label}
                    {face.tamil ? " · தமிழ்" : ""}
                  </option>
                ))}
              </optgroup>
            )}
            {groups.map(({ label, items }) => (
              <optgroup key={label} label={label}>
                {items.map((f) => (
                  <option key={f} value={f}>
                    {f}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
        <input
          type="file"
          hidden
          ref={input}
          aria-label="Upload font file"
          accept=".ttf,.otf,.woff,.woff2"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) void upload(file);
          }}
        />
        <button
          className="addFont"
          disabled={busy}
          aria-label="Add font"
          title="Add a TTF, OTF, WOFF or WOFF2 font up to 8 MB to this Mac’s caption library"
          onClick={() => input.current?.click()}
        >
          {busy ? (
            "Adding…"
          ) : (
            <>
              <span aria-hidden="true">+</span> Add font
            </>
          )}
        </button>
      </div>
      {error && <small role="alert">{error}</small>}
      {missing && !error && <small role="alert">Add the original font file to restore this design.</small>}
      {selected && !error && (
        <small role="status">
          Saved on this Mac
          {settings.language_mode === "tamil" && !selected.tamil ? " · Using Tamil fallback" : ""}
        </small>
      )}
    </div>
  );
}
