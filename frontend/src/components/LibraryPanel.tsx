import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import { api } from "../api/client";
import type { LibraryItem, LibraryListing, LibraryProfile } from "../api/types";
import { formatBytes, relativeTime } from "../lib/format";
import { ConfirmDialog } from "./Dialog";
import { CopyButton } from "./Markdown";
import { ArrowLeftIcon, LibraryIcon, TrashIcon, UploadIcon } from "./icons";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

type Filter = "all" | "image" | "dataset" | "document";

interface Upload {
  key: string;
  name: string;
  progress: number;
  state: "uploading" | "added" | "duplicate" | "failed";
  message?: string;
}

/** One line describing an item's shape: rows × columns, pages, or words. */
export function shapeOf(profile: LibraryProfile): string {
  if (profile.width !== undefined && profile.height !== undefined) return `${profile.width} × ${profile.height} px`;
  if (profile.family) return `${profile.family} ${profile.style ?? ""}`.trim();
  if (profile.columns && profile.rows !== undefined) {
    const rows = `${profile.rows.toLocaleString()} row${profile.rows === 1 ? "" : "s"}`;
    const columns = `${profile.column_count ?? profile.columns.length} column${profile.columns.length === 1 ? "" : "s"}`;
    const sheets = profile.sheets && profile.sheets.length > 1 ? ` · ${profile.sheets.length} sheets` : "";
    return `${rows} × ${columns}${sheets}`;
  }
  if (profile.pages !== undefined) return `${profile.pages} page${profile.pages === 1 ? "" : "s"}`;
  if (profile.words !== undefined) return `${profile.words.toLocaleString()} words`;
  if (profile.structure === "object") return `JSON object · ${profile.keys?.length ?? 0} keys`;
  if (profile.structure === "list") return `JSON list · ${profile.items?.toLocaleString() ?? 0} items`;
  return profile.format;
}

/** Settings → Library of Alexandria: everything uploaded to The Logos. */
export function LibraryPanel() {
  const [listing, setListing] = useState<LibraryListing | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [dragging, setDragging] = useState(false);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [selected, setSelected] = useState<LibraryItem | null>(null);
  const [pendingDelete, setPendingDelete] = useState<LibraryItem | null>(null);
  const [deleting, setDeleting] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      setListing(await api.library());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function addFiles(files: FileList | File[]) {
    const batch = Array.from(files).map((file, i) => ({ file, key: `${Date.now()}-${i}-${file.name}` }));
    setUploads((prev) => [...batch.map(({ file, key }) => ({ key, name: file.name, progress: 0, state: "uploading" as const })), ...prev]);
    const patch = (key: string, change: Partial<Upload>) =>
      setUploads((prev) => prev.map((u) => (u.key === key ? { ...u, ...change } : u)));
    // One at a time: steady progress, and the server is never flooded.
    for (const { file, key } of batch) {
      try {
        const result = await api.uploadToLibrary(file, (progress) => patch(key, { progress }));
        patch(key, {
          progress: 1,
          state: result.duplicate ? "duplicate" : "added",
          message: result.duplicate ? `Already in the library as “${result.item.name}”` : undefined,
        });
      } catch (e) {
        patch(key, { state: "failed", message: errorText(e) });
      }
    }
    await load();
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    if (event.dataTransfer.files.length) void addFiles(event.dataTransfer.files);
  }

  async function confirmDelete() {
    if (!pendingDelete) return;
    setDeleting(true);
    try {
      await api.deleteLibraryItem(pendingDelete.id);
      if (selected?.id === pendingDelete.id) setSelected(null);
      setPendingDelete(null);
      await load();
    } catch (e) {
      setError(errorText(e));
      setPendingDelete(null);
    } finally {
      setDeleting(false);
    }
  }

  const items = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return (listing?.items ?? []).filter(
      (item) =>
        (filter === "all" || item.kind === filter || (filter === "document" && item.kind === "font")) &&
        (!needle || item.name.toLowerCase().includes(needle) || String(item.meta?.prompt ?? "").toLowerCase().includes(needle)),
    );
  }, [listing, query, filter]);

  const counts = useMemo(() => {
    const all = listing?.items ?? [];
    return {
      all: all.length,
      image: all.filter((i) => i.kind === "image").length,
      dataset: all.filter((i) => i.kind === "dataset").length,
      document: all.filter((i) => i.kind === "document" || i.kind === "font").length,
    };
  }, [listing]);

  if (selected) {
    return (
      <>
        <ItemDetail item={selected} onBack={() => setSelected(null)} onDelete={() => setPendingDelete(selected)} />
        {pendingDelete && (
          <DeleteConfirm item={pendingDelete} busy={deleting} onConfirm={confirmDelete} onCancel={() => setPendingDelete(null)} />
        )}
      </>
    );
  }

  return (
    <div className="space-y-5 px-5 py-5">
      <header className="flex items-start gap-3">
        <span className="mt-0.5 text-bronze">
          <LibraryIcon size={28} />
        </span>
        <div>
          <h3 className="font-serif text-xl tracking-wide text-ivory">The Library of Alexandria</h3>
          <p className="text-xs text-muted">
            {listing
              ? `${counts.all} ${counts.all === 1 ? "scroll" : "scrolls"} · ${formatBytes(listing.total_bytes)} · everything you have entrusted to The Logos`
              : "Everything you have entrusted to The Logos"}
          </p>
        </div>
      </header>

      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`flex flex-col items-center justify-center rounded-lg border border-dashed px-4 py-6 text-center transition-colors ${
          dragging ? "border-bronze bg-bronze/10" : "border-line bg-obsidian/40"
        }`}
        data-testid="library-dropzone"
      >
        <UploadIcon size={22} className="text-bronze" />
        <p className="mt-2 text-sm text-parchment">Drop files here, or</p>
        <button type="button" className="btn-ghost mt-2" onClick={() => input.current?.click()}>
          Choose files
        </button>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          accept={listing?.formats.join(",")}
          aria-label="Files to add to the library"
          onChange={(e) => {
            if (e.target.files?.length) void addFiles(e.target.files);
            e.target.value = "";
          }}
        />
        <p className="mt-2 text-xs text-muted">
          Images: PNG, JPG, WebP · Data sets: CSV, TSV, Excel (.xlsx), JSON · Documents: PDF, Markdown, text · Fonts:
          TTF, OTF · up to{" "}
          {formatBytes(listing?.max_bytes ?? 50 * 1024 * 1024)} each
        </p>
      </div>

      {uploads.length > 0 && (
        <ul className="space-y-1" aria-label="Uploads">
          {uploads.map((upload) => (
            <li key={upload.key} className="rounded-md border border-line bg-obsidian/60 px-3 py-1.5 text-xs">
              <div className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate text-parchment">{upload.name}</span>
                <span
                  className={
                    upload.state === "failed" ? "text-terracotta" : upload.state === "uploading" ? "text-muted" : "text-olive"
                  }
                >
                  {upload.state === "uploading"
                    ? `${Math.round(upload.progress * 100)}%`
                    : upload.state === "added"
                      ? "Added"
                      : upload.state === "duplicate"
                        ? "Already there"
                        : "Not added"}
                </span>
              </div>
              {upload.state === "uploading" && (
                <div className="mt-1 h-0.5 overflow-hidden rounded bg-line">
                  <div className="h-full bg-bronze transition-all" style={{ width: `${upload.progress * 100}%` }} />
                </div>
              )}
              {upload.message && <p className={`mt-0.5 ${upload.state === "failed" ? "text-terracotta" : "text-muted"}`}>{upload.message}</p>}
            </li>
          ))}
        </ul>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <input
          className="field max-w-60 py-1.5"
          placeholder="Search the library…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label="Search the library"
        />
        <div className="flex gap-1" role="group" aria-label="Filter">
          {(["all", "image", "dataset", "document"] as const).map((f) => (
            <button
              key={f}
              type="button"
              aria-pressed={filter === f}
              onClick={() => setFilter(f)}
              className={`rounded-md border px-2.5 py-1 text-xs ${
                filter === f ? "border-bronze text-ivory" : "border-line text-muted hover:text-parchment"
              }`}
            >
              {{ all: "All", image: "Images", dataset: "Data sets", document: "Documents" }[f]} ({counts[f]})
            </button>
          ))}
        </div>
      </div>

      {error && <p role="alert" className="text-sm text-terracotta">{error}</p>}

      {listing === null ? (
        <p className="text-sm text-muted">Opening the stacks…</p>
      ) : listing.items.length === 0 ? (
        <p className="rounded-md border border-dashed border-line px-3 py-8 text-center font-serif text-parchment/80 italic">
          The shelves are empty. Add the first scroll above.
        </p>
      ) : items.length === 0 ? (
        <p className="text-sm text-muted">Nothing matches.</p>
      ) : (
        <ul className="divide-y divide-line/60 rounded-md border border-line" aria-label="Library items">
          {items.map((item) => (
            <li key={item.id} className="group flex items-center gap-3 px-3 py-2 hover:bg-charcoal/50">
              <button type="button" className="flex min-w-0 flex-1 items-center gap-3 text-left" onClick={() => setSelected(item)}>
                {item.kind === "image" ? (
                  <img
                    src={api.libraryFileUrl(item.id)}
                    alt=""
                    loading="lazy"
                    className="h-12 w-12 shrink-0 rounded border border-line object-cover"
                  />
                ) : (
                  <span className="w-12 shrink-0 rounded border border-line py-0.5 text-center font-mono text-[0.65rem] text-bronze uppercase">
                    {item.format === "markdown" ? "md" : item.format === "text" ? "txt" : item.format}
                  </span>
                )}
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-2">
                    <span className="truncate text-sm text-ivory">{item.name}</span>
                    {item.origin === "generated" && <span className="shrink-0 text-[0.65rem] text-bronze">Created by The Logos</span>}
                  </span>
                  <span className="block text-xs text-muted">
                    {shapeOf(item.profile)} · {formatBytes(item.size_bytes)} · {relativeTime(item.created_at)}
                  </span>
                </span>
              </button>
              <button
                type="button"
                className="icon-btn h-7 w-7 opacity-0 group-hover:opacity-100 focus:opacity-100 hover:text-terracotta max-md:opacity-100"
                aria-label={`Delete ${item.name}`}
                onClick={() => setPendingDelete(item)}
              >
                <TrashIcon size={14} />
              </button>
            </li>
          ))}
        </ul>
      )}

      <p className="text-xs text-muted">
        Ask about anything here in a conversation — for example “What is in my library?” or “Analyse sales.csv from my
        library”. The Logos can read these files but never changes or deletes them.
      </p>

      {pendingDelete && (
        <DeleteConfirm item={pendingDelete} busy={deleting} onConfirm={confirmDelete} onCancel={() => setPendingDelete(null)} />
      )}
    </div>
  );
}

function DeleteConfirm(props: { item: LibraryItem; busy: boolean; onConfirm: () => void; onCancel: () => void }) {
  return (
    <ConfirmDialog
      title="Remove from the library"
      message={
        <>
          “{props.item.name}” will be permanently deleted from the Library of Alexandria. This cannot be undone. The
          original file you uploaded from is not affected.
        </>
      }
      confirmLabel="Delete permanently"
      busy={props.busy}
      onConfirm={props.onConfirm}
      onCancel={props.onCancel}
    />
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap justify-between gap-x-4 py-0.5 text-sm">
      <span className="text-muted">{label}</span>
      <span className="min-w-0 text-right break-all text-parchment">{children}</span>
    </div>
  );
}

function format(value: number | undefined): string {
  if (value === undefined) return "";
  return Number.isInteger(value) ? value.toLocaleString() : value.toLocaleString(undefined, { maximumFractionDigits: 4 });
}

function ItemDetail({ item, onBack, onDelete }: { item: LibraryItem; onBack: () => void; onDelete: () => void }) {
  const profile = item.profile;
  const rows = Array.isArray(profile.preview) ? profile.preview : null;
  const text = typeof profile.preview === "string" ? profile.preview : null;

  return (
    <div className="space-y-5 px-5 py-5">
      <div className="flex items-center gap-2">
        <button type="button" className="btn-ghost" onClick={onBack}>
          <ArrowLeftIcon size={14} /> Library
        </button>
        <button type="button" className="btn-danger ml-auto" onClick={onDelete}>
          <TrashIcon size={14} /> Delete
        </button>
      </div>

      <div>
        <h3 className="font-serif text-xl break-all text-ivory">{item.name}</h3>
        <p className="text-xs text-muted">
          {{ dataset: "Data set", document: "Document", image: "Image", font: "Font" }[item.kind]} · {shapeOf(profile)}
          {item.origin === "generated" ? " · Created by The Logos" : ""}
        </p>
      </div>

      {item.kind === "image" && (
        <a href={api.libraryFileUrl(item.id)} target="_blank" rel="noopener noreferrer" title="Open full size">
          <img
            src={api.libraryFileUrl(item.id)}
            alt={item.name}
            className="max-h-[32rem] w-auto max-w-full rounded-md border border-line bg-ash object-contain"
          />
        </a>
      )}

      {item.meta && (
        <div className="rounded-md border border-line bg-obsidian/60 px-4 py-2">
          {Object.entries(item.meta)
            .filter(([key]) => key !== "source")
            .map(([key, value]) => (
              <Fact key={key} label={key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase())}>
                {typeof value === "string" ? value : JSON.stringify(value)}
              </Fact>
            ))}
        </div>
      )}

      <div className="rounded-md border border-line bg-obsidian/60 px-4 py-2">
        <Fact label="Format">{item.format.toUpperCase()}{profile.encoding ? ` · ${profile.encoding}` : ""}</Fact>
        <Fact label="Size">{formatBytes(item.size_bytes)}</Fact>
        <Fact label="Added">{new Date(item.created_at).toLocaleString()}</Fact>
        {profile.title && <Fact label="Title">{profile.title}</Fact>}
        <Fact label="File">
          <a className="text-bronze-bright underline underline-offset-2" href={api.libraryFileUrl(item.id, true)}>
            Download
          </a>
        </Fact>
        <Fact label="Stored at">
          <span className="font-mono text-xs">{item.path}</span> <CopyButton text={item.path} label="Copy path" />
        </Fact>
      </div>

      {profile.sheets && profile.sheets.length > 0 && (
        <section className="space-y-1">
          <h4 className="smallcaps text-sm text-bronze">Sheets</h4>
          <ul className="text-sm text-parchment">
            {profile.sheets.map((sheet) => (
              <li key={sheet.name}>
                {sheet.name} <span className="text-xs text-muted">— {sheet.rows.toLocaleString()} rows × {sheet.columns} columns{sheet.name === profile.sheet ? " (shown below)" : ""}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {profile.columns && (
        <section className="space-y-1">
          <h4 className="smallcaps text-sm text-bronze">Columns</h4>
          <div className="overflow-x-auto rounded-md border border-line">
            <table className="w-full text-left text-xs">
              <thead className="bg-charcoal text-muted">
                <tr>
                  <th className="px-2 py-1.5 font-normal">Name</th>
                  <th className="px-2 py-1.5 font-normal">Type</th>
                  <th className="px-2 py-1.5 font-normal">Missing</th>
                  <th className="px-2 py-1.5 font-normal">Range / examples</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60">
                {profile.columns.map((column) => (
                  <tr key={column.name}>
                    <td className="px-2 py-1 font-mono text-ivory">{column.name}</td>
                    <td className="px-2 py-1 text-parchment">{column.type}</td>
                    <td className="px-2 py-1 text-parchment">{column.missing}</td>
                    <td className="px-2 py-1 text-muted">
                      {column.min !== undefined
                        ? `${format(column.min)} – ${format(column.max)} · mean ${format(column.mean)}`
                        : column.examples.join(", ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {rows && profile.columns && rows.length > 0 && (
        <section className="space-y-1">
          <h4 className="smallcaps text-sm text-bronze">First rows</h4>
          <div className="overflow-x-auto rounded-md border border-line">
            <table className="w-full text-left font-mono text-xs whitespace-nowrap">
              <thead className="bg-charcoal text-muted">
                <tr>
                  {profile.columns.map((column) => (
                    <th key={column.name} className="px-2 py-1.5 font-normal">
                      {column.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60 text-parchment">
                {rows.map((row, i) => (
                  <tr key={i}>
                    {row.map((cell, j) => (
                      <td key={j} className="px-2 py-1">
                        {cell}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {profile.headings && profile.headings.length > 0 && (
        <section className="space-y-1">
          <h4 className="smallcaps text-sm text-bronze">Headings</h4>
          <ul className="list-disc pl-5 text-sm text-parchment">
            {profile.headings.slice(0, 20).map((heading, i) => (
              <li key={i}>{heading}</li>
            ))}
          </ul>
        </section>
      )}

      {profile.keys && profile.keys.length > 0 && (
        <section className="space-y-1">
          <h4 className="smallcaps text-sm text-bronze">Keys</h4>
          <p className="font-mono text-xs text-parchment">{profile.keys.join(", ")}</p>
        </section>
      )}

      {text && (
        <section className="space-y-1">
          <h4 className="smallcaps text-sm text-bronze">{item.kind === "document" ? "Opening" : "Preview"}</h4>
          <pre className="max-h-72 overflow-auto rounded-md border border-line bg-[#0b0b0b] p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap text-parchment">
            {text || "(no text could be extracted)"}
          </pre>
        </section>
      )}
    </div>
  );
}
