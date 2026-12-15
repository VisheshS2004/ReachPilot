"use client";
// Prompts once for the API access passphrase when a locked backend responds with HTTP 401.

import { useQueryClient } from "@tanstack/react-query";
import { FormEvent, useEffect, useState } from "react";

import { Alert, Button, Modal } from "@/components/ui";
import { API_UNAUTHORIZED_EVENT, getStoredApiKey, setStoredApiKey } from "@/lib/api";

export function ApiAuthGate() {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const onUnauthorized = () => {
      if (getStoredApiKey()) {
        setError("Saved access key was rejected. Please enter the current passphrase.");
      } else {
        setError(null);
      }
      setOpen(true);
    };
    window.addEventListener(API_UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(API_UNAUTHORIZED_EVENT, onUnauthorized);
  }, []);

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const cleaned = passphrase.trim();
    if (!cleaned) {
      setError("Please enter your API access key.");
      return;
    }
    setStoredApiKey(cleaned);
    setPassphrase("");
    setError(null);
    setOpen(false);
    void queryClient.invalidateQueries();
  };

  return (
    <Modal open={open} onClose={() => setOpen(false)} title="Unlock Outreach Agent">
      <form onSubmit={handleSubmit} className="space-y-4">
        <p className="text-sm text-slate-600">
          This backend requires an API access key (<code className="font-mono text-xs">API_SECRET_KEY</code>). It will be saved only in this
          browser.
        </p>

        {error && <Alert tone="error">{error}</Alert>}

        <div>
          <label htmlFor="api-access-key" className="block text-sm font-medium text-slate-800">
            Access key
          </label>
          <input
            id="api-access-key"
            type="password"
            value={passphrase}
            onChange={(e) => setPassphrase(e.target.value)}
            placeholder="Paste API_SECRET_KEY..."
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 sm:text-sm"
            autoFocus
            required
          />
        </div>

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="secondary" className="w-full sm:w-auto" onClick={() => setOpen(false)}>
            Dismiss
          </Button>
          <Button type="submit" className="w-full sm:w-auto">
            Unlock
          </Button>
        </div>
      </form>
    </Modal>
  );
}
