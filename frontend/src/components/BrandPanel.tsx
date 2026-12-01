import { useEffect, useMemo, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { Brand, BrandFonts, FontChoice, LibraryItem } from "../api/types";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

const COLOURS: { key: "primary" | "secondary" | "accent" | "text"; label: string; hint: string }[] = [
  { key: "primary", label: "Panels", hint: "Behind text on images" },
  { key: "secondary", label: "Secondary", hint: "Supporting colour" },
  { key: "accent", label: "Accent", hint: "Buttons and highlights" },
  { key: "text", label: "Text on images", hint: "Replaced automatically if it would not read" },
];

function encode(choice: FontChoice): string {
  return choice.library_id !== null ? `lib:${choice.library_id}` : `sys:${choice.system_file ?? ""}`;
}

function decode(value: string): FontChoice {
  return value.startsWith("lib:")
    ? { library_id: Number(value.slice(4)), system_file: null }
    : { library_id: null, system_file: value.slice(4) };
}

/** Settings → Brand: what compose_marketing uses for every finished image. */
export function BrandPanel() {
  const [brand, setBrand] = useState<Brand | null>(null);
  const [fonts, setFonts] = useState<BrandFonts | null>(null);
  const [images, setImages] = useState<LibraryItem[]>([]);
  const [state, setState] = useState<{ saving: boolean; message: string | null; error: boolean }>({ saving: false, message: null, error: false });

  useEffect(() => {
    Promise.all([api.brand(), api.brandFonts(), api.library()])
      .then(([b, f, l]) => {
        setBrand(b);
        setFonts(f);
        setImages(l.items.filter((item) => item.kind === "image"));
      })
      .catch((e) => setState({ saving: false, message: errorText(e), error: true }));
  }, []);

  const familyOf = useMemo(() => {
    const map = new Map<string, string>();
    fonts?.system.forEach((f) => map.set(`sys:${f.file}`, f.family));
    fonts?.library.forEach((f) => map.set(`lib:${f.library_id}`, f.family));
    return (choice: FontChoice) => map.get(encode(choice)) ?? "serif";
  }, [fonts]);

  if (!brand || !fonts) {
    return <p className="px-5 py-6 text-sm text-muted">{state.message ?? "Loading…"}</p>;
  }

  const update = (changes: Partial<Brand>) => setBrand({ ...brand, ...changes });

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!brand) return;
    setState({ saving: true, message: null, error: false });
    try {
      setBrand(await api.saveBrand(brand));
      setState({ saving: false, message: "Saved.", error: false });
    } catch (e) {
      setState({ saving: false, message: errorText(e), error: true });
    }
  }

  const fontSelect = (label: string, id: string, value: FontChoice, onChange: (choice: FontChoice) => void) => (
    <div>
      <label className="label" htmlFor={id}>
        {label}
      </label>
      <select id={id} className="field" value={encode(value)} onChange={(e) => onChange(decode(e.target.value))}>
        {fonts.library.length > 0 && (
          <optgroup label="Your fonts (Library)">
            {fonts.library.map((f) => (
              <option key={f.library_id} value={`lib:${f.library_id}`}>
                {f.family} {f.style}
              </option>
            ))}
          </optgroup>
        )}
        <optgroup label="Installed in Windows">
          {fonts.system.map((f) => (
            <option key={f.file} value={`sys:${f.file}`}>
              {f.family} {f.style}
            </option>
          ))}
        </optgroup>
      </select>
    </div>
  );

  return (
    <form onSubmit={save} className="space-y-6 px-5 py-5">
      <p className="text-xs text-muted">
        Used for every finished marketing image. Words are typeset exactly — never generated — in these fonts and colours.
      </p>

      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label className="label" htmlFor="brand-name">
            Brand name
          </label>
          <input id="brand-name" className="field" value={brand.name} maxLength={120} onChange={(e) => update({ name: e.target.value })} />
        </div>
        <div>
          <label className="label" htmlFor="brand-tagline">
            Tagline
          </label>
          <input id="brand-tagline" className="field" value={brand.tagline} maxLength={200} onChange={(e) => update({ tagline: e.target.value })} />
        </div>
      </div>

      <fieldset>
        <legend className="smallcaps mb-3 text-sm text-bronze">Colours</legend>
        <div className="grid gap-4 sm:grid-cols-2">
          {COLOURS.map(({ key, label, hint }) => (
            <div key={key} className="flex items-center gap-3">
              <input
                type="color"
                value={brand[key]}
                onChange={(e) => update({ [key]: e.target.value.toUpperCase() } as Partial<Brand>)}
                className="h-10 w-12 cursor-pointer rounded border border-line bg-transparent"
                aria-label={`${label} colour`}
              />
              <div className="min-w-0 flex-1">
                <input
                  className="field py-1 font-mono text-xs"
                  value={brand[key]}
                  maxLength={7}
                  onChange={(e) => update({ [key]: e.target.value } as Partial<Brand>)}
                  aria-label={`${label} hex`}
                />
                <p className="mt-0.5 text-xs text-muted">
                  {label} — {hint}
                </p>
              </div>
            </div>
          ))}
        </div>
      </fieldset>

      <fieldset className="grid gap-4 sm:grid-cols-2">
        <legend className="smallcaps mb-3 text-sm text-bronze">Fonts</legend>
        {fontSelect("Headlines", "heading-font", brand.heading_font, (c) => update({ heading_font: c }))}
        {fontSelect("Body and buttons", "body-font", brand.body_font, (c) => update({ body_font: c }))}
      </fieldset>

      <fieldset>
        <legend className="smallcaps mb-3 text-sm text-bronze">Logo</legend>
        {images.length === 0 ? (
          <p className="text-xs text-muted">Add your logo (PNG with transparency works best) to the Library of Alexandria, then choose it here.</p>
        ) : (
          <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Logo">
            <button
              type="button"
              role="radio"
              aria-checked={brand.logo === null}
              onClick={() => update({ logo: null })}
              className={`h-16 w-16 rounded border text-xs ${brand.logo === null ? "border-bronze text-ivory" : "border-line text-muted"}`}
            >
              No logo
            </button>
            {images.map((image) => (
              <button
                key={image.id}
                type="button"
                role="radio"
                aria-checked={brand.logo === image.id}
                onClick={() => update({ logo: image.id })}
                title={image.name}
                className={`h-16 w-16 overflow-hidden rounded border bg-ash ${brand.logo === image.id ? "border-bronze ring-1 ring-bronze" : "border-line"}`}
              >
                <img src={api.libraryFileUrl(image.id)} alt={image.name} className="h-full w-full object-contain" />
              </button>
            ))}
          </div>
        )}
      </fieldset>

      <section aria-label="Preview">
        <h3 className="smallcaps mb-2 text-sm text-bronze">Preview</h3>
        <div className="rounded-md p-5" style={{ background: brand.primary }}>
          <p className="text-2xl leading-tight" style={{ fontFamily: `"${familyOf(brand.heading_font)}", serif`, color: brand.text }}>
            {brand.name || "Your headline here"}
          </p>
          <p className="mt-1 text-sm" style={{ fontFamily: `"${familyOf(brand.body_font)}", sans-serif`, color: brand.text, opacity: 0.9 }}>
            {brand.tagline || "A supporting line of copy"}
          </p>
          <span
            className="mt-3 inline-block rounded-full px-4 py-1.5 text-sm"
            style={{ background: brand.accent, color: "#111111", fontFamily: `"${familyOf(brand.body_font)}", sans-serif` }}
          >
            Call to action
          </span>
        </div>
        <p className="mt-1 text-xs text-muted">
          Sizes: {Object.entries(fonts.formats).map(([name, size]) => `${name.replace(/_/g, " ")} ${size}`).join(" · ")}
        </p>
      </section>

      <div className="flex items-center justify-end gap-3 border-t border-line pt-4">
        {state.message && (
          <span role="status" className={`text-sm ${state.error ? "text-terracotta" : "text-olive"}`}>
            {state.message}
          </span>
        )}
        <button type="submit" className="btn-primary" disabled={state.saving}>
          {state.saving ? "Saving…" : "Save brand"}
        </button>
      </div>
    </form>
  );
}
