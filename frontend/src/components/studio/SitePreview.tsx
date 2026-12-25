import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import type { Site } from "../../api/types";

const DESKTOP_WIDTH = 1280;
const PHONE_WIDTH = 390;

export type Device = "desktop" | "phone";

/** The finished page itself, not a picture of it: scaled to fit on a desktop width, or at a phone's width. */
export function SitePreview({ site, device }: { site: Site; device: Device }) {
  const frame = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = frame.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const page = device === "phone" ? PHONE_WIDTH : DESKTOP_WIDTH;
  const scale = width ? Math.min(1, width / page) : 1;
  return (
    <div ref={frame} className="h-[62vh] min-h-96 overflow-hidden rounded-lg border border-line bg-charcoal">
      <div className="mx-auto h-full overflow-hidden" style={{ width: page * scale }}>
        <iframe
          key={site.updated_at}
          src={`${api.siteUrl(site.id)}?v=${encodeURIComponent(site.updated_at)}`}
          title={`The ${site.prospect_name} website, ${device === "phone" ? "phone" : "desktop"} width`}
          sandbox="allow-same-origin"
          className="origin-top-left border-0 bg-white"
          style={{ width: page, height: `${100 / scale}%`, transform: `scale(${scale})` }}
        />
      </div>
    </div>
  );
}
