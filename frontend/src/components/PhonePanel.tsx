import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { PhonePairLink, PhoneStatus } from "../api/types";

/**
 * Phone access: on this computer, a QR code the phone scans to connect and sign in.
 * The code works once, for a few minutes, and only appears when asked for.
 */
export function PhonePanel() {
  const [status, setStatus] = useState<PhoneStatus | null>(null);
  const [link, setLink] = useState<PhonePairLink | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .phone()
      .then(setStatus)
      .catch(() => setError("Could not check phone access."));
  }, []);

  async function showCode() {
    setBusy(true);
    setError(null);
    try {
      setLink(await api.pairPhone());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not make a QR code.");
    } finally {
      setBusy(false);
    }
  }

  if (error && !status) return <p className="text-terracotta">{error}</p>;
  if (!status) return <p className="text-muted">Checking…</p>;
  if (!status.enabled) {
    return (
      <p className="text-muted">
        Phone access is off. To use The Logos from your phone on the same Wi-Fi, run{" "}
        <code className="font-mono">phone-access.ps1</code> in The Logos folder, then click The Logos icon to restart
        it.
      </p>
    );
  }
  if (!status.this_computer) return <p className="text-muted">This device is connected over the home Wi-Fi.</p>;

  return (
    <div className="space-y-3">
      <p className="text-muted">
        Scan a QR code with your phone's camera to open The Logos there, already signed in. The phone must be on the
        same Wi-Fi.
      </p>
      {link ? (
        <div className="flex flex-wrap items-center gap-4">
          <img src={link.qr} alt="QR code to connect your phone" className="h-44 w-44 rounded-md bg-white" />
          <div className="min-w-0 flex-1 space-y-2">
            <p className="text-parchment">Works once, for {Math.round(link.expires_in / 60)} minutes.</p>
            <p className="font-mono text-xs break-all text-muted">{link.url}</p>
            <button type="button" className="btn-ghost" disabled={busy} onClick={showCode}>
              {busy ? "Making…" : "New code"}
            </button>
          </div>
        </div>
      ) : (
        <button type="button" className="btn-ghost" disabled={busy} onClick={showCode}>
          {busy ? "Making…" : "Show QR code"}
        </button>
      )}
      {error && <p className="text-terracotta">{error}</p>}
    </div>
  );
}
