import React, { useState, useEffect } from 'react';
import { Copy, CheckCircle, Loader, ExternalLink } from 'lucide-react';
import { pluginAPI } from '../../services/api.js';

export function BYOSetupGuide({ plugin }) {
  const [assets, setAssets] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [copiedKey, setCopiedKey] = useState(null);

  useEffect(() => {
    pluginAPI.fetchSetupAssets(plugin.id)
      .then(data => { setAssets(data); setLoading(false); })
      .catch(err => { setError(err.message || 'Failed to load setup guide'); setLoading(false); });
  }, [plugin.id]);

  const handleCopy = async (text, key) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 2000);
    } catch {
      // no-op
    }
  };

  if (loading) {
    return (
      <div className="flex items-center gap-2 text-text-3 text-sm">
        <Loader size={13} className="animate-spin" />
        Loading setup guide…
      </div>
    );
  }

  if (error) {
    return (
      <p className="text-sm text-rose rounded-md bg-rose/10 border border-rose/20 px-3 py-2">
        Failed to load setup guide: {error}
      </p>
    );
  }

  if (!assets || Object.keys(assets).length === 0) return null;

  return (
    <div className="space-y-4 p-4 bg-surface-2/50 rounded-lg border border-border">
      <h3 className="text-sm font-semibold text-text">Setup Guide</h3>

      {assets.webhook_url && (
        <div>
          <p className="text-xs text-text-3 mb-1.5">Webhook URL</p>
          <div className="flex items-center gap-2">
            <code className="flex-1 text-xs bg-bg rounded-md border border-border px-3 py-2 text-text-2 overflow-auto">
              {assets.webhook_url}
            </code>
            <button
              onClick={() => handleCopy(assets.webhook_url, 'webhook')}
              className="p-1.5 rounded-md bg-surface hover:bg-surface-2 border border-border text-text-3 hover:text-text shrink-0 transition-colors"
              title="Copy webhook URL"
            >
              {copiedKey === 'webhook' ? (
                <CheckCircle size={13} className="text-emerald" />
              ) : (
                <Copy size={13} />
              )}
            </button>
          </div>
        </div>
      )}

      {assets.pat_instructions && (
        <div>
          <p className="text-xs text-text-3 mb-1.5">PAT Instructions</p>
          <ol className="list-decimal list-inside space-y-1">
            {assets.pat_instructions.map((step, i) => (
              <li key={i} className="text-xs text-text-2">{step}</li>
            ))}
          </ol>
        </div>
      )}

      {assets.instructions && (
        <div>
          <p className="text-xs text-text-3 mb-1.5">Instructions</p>
          <ol className="list-decimal list-inside space-y-1">
            {assets.instructions.map((step, i) => (
              <li key={i} className="text-xs text-text-2">{step}</li>
            ))}
          </ol>
        </div>
      )}

      {(assets.create_pat_url || assets.create_api_key_url) && (
        <div className="flex flex-wrap gap-3">
          {assets.create_pat_url && (
            <a
              href={assets.create_pat_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-xs text-accent-2 hover:text-accent"
            >
              Create a new token <ExternalLink size={11} />
            </a>
          )}
          {assets.create_api_key_url && (
            <a
              href={assets.create_api_key_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-xs text-accent-2 hover:text-accent"
            >
              Create API key <ExternalLink size={11} />
            </a>
          )}
        </div>
      )}
    </div>
  );
}
