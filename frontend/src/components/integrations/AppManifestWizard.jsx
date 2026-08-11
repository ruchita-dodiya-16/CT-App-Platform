import React, { useState, useEffect } from 'react';
import { Copy, ExternalLink, CheckCircle, Loader, ChevronRight } from 'lucide-react';
import { pluginAPI } from '../../services/api.js';
import { PATForm } from './PATForm.jsx';
import Button from '../ui/Button.jsx';

export function AppManifestWizard({ plugin, orgId, onComplete, onCancel }) {
  const flow = plugin?.connect_flow;
  const steps = flow?.steps || [];
  const [currentStep, setCurrentStep] = useState(0);
  const [assets, setAssets] = useState(null);
  const [assetsLoading, setAssetsLoading] = useState(true);
  const [assetsError, setAssetsError] = useState(null);
  const [copied, setCopied] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [stepError, setStepError] = useState(null);

  useEffect(() => {
    pluginAPI.fetchSetupAssets(plugin.id)
      .then(data => { setAssets(data); setAssetsLoading(false); })
      .catch(err => { setAssetsError(err.message || 'Failed to load setup assets'); setAssetsLoading(false); });
  }, [plugin.id]);

  const step = steps[currentStep];

  const handleCopy = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // fallback: no-op — user can select text manually
    }
  };

  const handleCredentialsSubmit = async (values) => {
    setStepError(null);
    setSubmitting(true);
    try {
      await pluginAPI.connect(plugin.id, { step: 'credentials', ...values });
      setCurrentStep(prev => prev + 1);
    } catch (err) {
      setStepError(err.message || 'Failed to save credentials');
    } finally {
      setSubmitting(false);
    }
  };

  const handleOAuthInstall = async () => {
    setStepError(null);
    try {
      const url = await pluginAPI.startOAuthConnect(plugin.id, orgId, window.location.href);
      if (url) window.location.href = url;
    } catch (err) {
      setStepError(err.message || 'Failed to start OAuth flow');
    }
  };

  const manifestJson = assets?.manifest ? JSON.stringify(assets.manifest, null, 2) : '';

  return (
    <div className="space-y-6">
      {/* Step indicators */}
      <div className="flex items-center gap-1.5 flex-wrap">
        {steps.map((s, i) => (
          <React.Fragment key={s.id}>
            <div className={`flex items-center gap-1.5 text-sm ${
              i === currentStep ? 'text-text font-medium' :
              i < currentStep ? 'text-emerald' : 'text-text-3'
            }`}>
              <span className={`w-5 h-5 rounded-full flex items-center justify-center text-[11px] border shrink-0 ${
                i === currentStep
                  ? 'border-accent bg-accent/20 text-accent-2'
                  : i < currentStep
                  ? 'border-emerald bg-emerald/20 text-emerald'
                  : 'border-border text-text-3'
              }`}>
                {i < currentStep ? <CheckCircle size={11} /> : i + 1}
              </span>
              {s.title}
            </div>
            {i < steps.length - 1 && <ChevronRight size={13} className="text-text-3 shrink-0" />}
          </React.Fragment>
        ))}
      </div>

      {/* Loading / error states */}
      {assetsLoading && (
        <div className="flex justify-center py-8">
          <Loader className="animate-spin text-accent" size={22} />
        </div>
      )}
      {assetsError && (
        <p className="text-sm text-rose rounded-md bg-rose/10 border border-rose/20 px-3 py-2">{assetsError}</p>
      )}
      {stepError && (
        <p className="text-sm text-rose rounded-md bg-rose/10 border border-rose/20 px-3 py-2">{stepError}</p>
      )}

      {/* Step: manifest */}
      {!assetsLoading && step?.asset_key === 'manifest' && (
        <div className="space-y-3">
          <p className="text-sm text-text-2">
            Copy the Slack App Manifest below and use it to create your app at{' '}
            <a
              href={assets?.create_app_url}
              target="_blank"
              rel="noopener noreferrer"
              className="text-accent-2 hover:underline"
            >
              api.slack.com/apps
            </a>.
          </p>
          <div className="relative">
            <pre className="bg-bg rounded-lg border border-border p-4 text-xs text-text-2 overflow-auto max-h-60 leading-relaxed">
              {manifestJson}
            </pre>
            <button
              onClick={() => handleCopy(manifestJson)}
              className="absolute top-2 right-2 p-1.5 rounded-md bg-surface hover:bg-surface-2 border border-border text-text-3 hover:text-text transition-colors"
              title="Copy manifest"
            >
              {copied ? <CheckCircle size={13} className="text-emerald" /> : <Copy size={13} />}
            </button>
          </div>
          <div className="flex gap-2 flex-wrap">
            <a href={assets?.create_app_url} target="_blank" rel="noopener noreferrer">
              <Button variant="primary" size="sm">
                <ExternalLink size={13} className="mr-1" />
                Open create-app page
              </Button>
            </a>
            <Button onClick={() => setCurrentStep(1)} variant="secondary" size="sm">
              Next: Paste credentials →
            </Button>
          </div>
        </div>
      )}

      {/* Step: credentials (fields present) */}
      {!assetsLoading && step?.fields && (
        <div className="space-y-3">
          <p className="text-sm text-text-2">Paste the credentials from your Slack app's Basic Information page.</p>
          <PATForm
            plugin={{
              ...plugin,
              connect_flow: {
                ...step,
                type: 'form',
                submit_label: 'Save & continue',
                test_connection: step.test_connection,
              },
            }}
            onSubmit={handleCredentialsSubmit}
            onCancel={onCancel}
            loading={submitting}
          />
        </div>
      )}

      {/* Step: oauth install */}
      {!assetsLoading && step?.action === 'oauth' && (
        <div className="space-y-3">
          <p className="text-sm text-text-2">Install the app to your Slack workspace to complete the connection.</p>
          <div className="flex gap-2">
            <Button onClick={handleOAuthInstall} variant="primary">
              <ExternalLink size={13} className="mr-1" />
              Install to workspace
            </Button>
            <Button onClick={onCancel} variant="ghost">Cancel</Button>
          </div>
        </div>
      )}
    </div>
  );
}
