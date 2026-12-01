import { api } from "../api/client";
import type { Attachment } from "../api/types";
import { CloseIcon, ImageIcon } from "./icons";

/** Images from the library, shown as thumbnails; other files as named chips. */
export function AttachmentList({
  attachments,
  size = "small",
  onRemove,
}: {
  attachments: Attachment[];
  size?: "small" | "large";
  onRemove?: (attachment: Attachment) => void;
}) {
  const images = attachments.filter((a) => a.kind === "image");
  const files = attachments.filter((a) => a.kind !== "image");
  return (
    <div className="space-y-1.5" data-testid="attachments">
      {images.length > 0 && (
        <div className={`flex flex-wrap gap-2 ${size === "large" ? "" : ""}`}>
          {images.map((image) => (
            <figure key={image.id} className="group/att relative">
              <a href={api.libraryFileUrl(image.id)} target="_blank" rel="noopener noreferrer" title={`Open ${image.name}`}>
                <img
                  src={api.libraryFileUrl(image.id)}
                  alt={image.name}
                  loading="lazy"
                  className={`rounded-md border border-line bg-ash object-cover ${
                    size === "large" ? "max-h-[28rem] w-auto max-w-full object-contain" : "h-20 w-20"
                  }`}
                />
              </a>
              {size === "large" && <figcaption className="mt-1 text-xs text-muted">{image.name}</figcaption>}
              {onRemove && (
                <button
                  type="button"
                  onClick={() => onRemove(image)}
                  className="absolute -top-1.5 -right-1.5 rounded-full border border-line bg-obsidian p-0.5 text-muted hover:text-ivory"
                  aria-label={`Remove ${image.name}`}
                >
                  <CloseIcon size={12} />
                </button>
              )}
            </figure>
          ))}
        </div>
      )}
      {files.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {files.map((file) => (
            <span key={file.id} className="inline-flex items-center gap-1.5 rounded-md border border-line bg-ash px-2 py-1 text-xs text-parchment">
              <ImageIcon size={12} className="hidden" />
              <span className="font-mono text-[0.65rem] text-bronze uppercase">{file.format}</span>
              <a href={api.libraryFileUrl(file.id)} className="max-w-48 truncate hover:text-ivory">
                {file.name}
              </a>
              {onRemove && (
                <button type="button" onClick={() => onRemove(file)} className="text-muted hover:text-ivory" aria-label={`Remove ${file.name}`}>
                  <CloseIcon size={12} />
                </button>
              )}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
