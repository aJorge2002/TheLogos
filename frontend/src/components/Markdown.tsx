import { Children, isValidElement, memo, useMemo, useState, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { copyText } from "../lib/format";
import { highlight } from "../lib/highlight";
import { CheckIcon, CopyIcon } from "./icons";

function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (isValidElement<{ children?: ReactNode }>(node)) return textOf(node.props.children);
  return "";
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="inline-flex items-center gap-1.5 rounded px-1.5 py-0.5 text-xs text-muted transition-colors hover:text-ivory"
      onClick={async () => {
        if (await copyText(text)) {
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1500);
        }
      }}
      aria-label={copied ? "Copied" : label}
    >
      {copied ? <CheckIcon size={14} /> : <CopyIcon size={14} />}
      <span>{copied ? "Copied" : label}</span>
    </button>
  );
}

export function CodeBlock({ code, language }: { code: string; language?: string }) {
  const tokens = useMemo(() => highlight(code, language), [code, language]);
  return (
    <div className="not-prose my-3 overflow-hidden rounded-lg border border-line bg-ash">
      <div className="flex items-center justify-between border-b border-line py-1 pr-1.5 pl-3">
        <span className="text-xs text-muted">{language ?? "text"}</span>
        <CopyButton text={code} label="Copy code" />
      </div>
      <pre className="overflow-x-auto px-3 py-2.5 text-[13px] leading-relaxed">
        <code className="font-mono text-ivory/90">
          {tokens.map((t, i) => (t.kind ? <span key={i} className={`tok-${t.kind}`}>{t.text}</span> : t.text))}
        </code>
      </pre>
    </div>
  );
}

const components: Components = {
  pre({ children }) {
    const child = Children.toArray(children)[0];
    const props = isValidElement<{ className?: string; children?: ReactNode }>(child) ? child.props : {};
    const language = /language-([\w+#.-]+)/.exec(props.className ?? "")?.[1];
    return <CodeBlock code={textOf(props.children).replace(/\n$/, "")} language={language} />;
  },
  a({ node: _node, ...props }) {
    return <a {...props} target="_blank" rel="noopener noreferrer" />;
  },
  // Only Library images: an image from elsewhere would make the app contact the internet, and
  // models invent file paths. Anything else is shown as its description.
  img({ node: _node, src, alt }) {
    if (typeof src === "string" && /^\/api\/(library|incognito\/[\w-]+\/library)\/\d+\/file$/.test(src)) {
      return <img src={src} alt={alt ?? ""} className="my-2 max-h-96 rounded border border-line" />;
    }
    return <span className="text-muted">{alt || "image"}</span>;
  },
};

/** Markdown renderer. Raw HTML in model output is not rendered. */
export const Markdown = memo(function Markdown({ text }: { text: string }) {
  return (
    <div className="prose-logos">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {text}
      </ReactMarkdown>
    </div>
  );
});
