import React, { useState } from 'react';
import { Eye, EyeOff, ExternalLink, CheckCircle, XCircle, Loader } from 'lucide-react';
import { pluginAPI } from '../../services/api.js';
import Button from '../ui/Button.jsx';

export function PATForm({ plugin, onSubmit, onCancel, loading = false }) {
  const flow = plugin?.connect_flow;
  const fields = flow?.fields || [];
  const [values, setValues] = useState({});
  const [shown, setShown] = useState({});
  const [errors, setErrors] = useState({});
  const [testResult, setTestResult] = useState(null);
  const [testing, setTesting] = useState(false);

  const validate = () => {
    const errs = {};
    fields.forEach(f => {
      if (f.required && !values[f.key]?.trim()) errs[f.key] = `${f.label} is required`;
      if (f.type === 'url' && values[f.key] && !/^https?:\/\//i.test(values[f.key])) {
        errs[f.key] = 'Must be a valid URL starting with http:// or https://';
      }
    });
    return errs;
  };

  const handleTest = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      const result = await pluginAPI.testConnection(plugin.id);
      setTestResult(result);
    } catch (err) {
      setTestResult({ ok: false, details: err.message || 'Test failed' });
    } finally {
      setTesting(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    const errs = validate();
    if (Object.keys(errs).length) { setErrors(errs); return; }
    onSubmit?.(values);
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      {fields.map(f => (
        <div key={f.key}>
          <label className="block text-sm font-medium text-text-2 mb-1">
            {f.label}
            {f.required && <span className="text-rose ml-1">*</span>}
          </label>
          <div className="relative">
            {f.type === 'password' ? (
              <>
                <input
                  type={shown[f.key] ? 'text' : 'password'}
                  value={values[f.key] || ''}
                  onChange={e => setValues(v => ({ ...v, [f.key]: e.target.value }))}
                  placeholder={f.placeholder || ''}
                  className="w-full bg-surface-2 border border-border rounded-md px-3 py-2 pr-10 text-sm text-text placeholder:text-text-3 focus:outline-none focus:border-accent/60 focus:ring-1 focus:ring-accent/30"
                />
                <button
                  type="button"
                  onClick={() => setShown(s => ({ ...s, [f.key]: !s[f.key] }))}
                  className="absolute right-2 top-2.5 text-text-3 hover:text-text-2"
                >
                  {shown[f.key] ? <EyeOff size={15} /> : <Eye size={15} />}
                </button>
              </>
            ) : f.type === 'select' ? (
              <select
                value={values[f.key] || ''}
                onChange={e => setValues(v => ({ ...v, [f.key]: e.target.value }))}
                className="w-full bg-surface-2 border border-border rounded-md px-3 py-2 text-sm text-text focus:outline-none focus:border-accent/60 focus:ring-1 focus:ring-accent/30"
              >
                <option value="">Select…</option>
                {(f.options || []).map(o => (
                  <option key={o.value} value={o.value}>{o.label}</option>
                ))}
              </select>
            ) : (
              <input
                type={f.type || 'text'}
                value={values[f.key] || ''}
                onChange={e => setValues(v => ({ ...v, [f.key]: e.target.value }))}
                placeholder={f.placeholder || ''}
                className="w-full bg-surface-2 border border-border rounded-md px-3 py-2 text-sm text-text placeholder:text-text-3 focus:outline-none focus:border-accent/60 focus:ring-1 focus:ring-accent/30"
              />
            )}
          </div>
          {f.help && <p className="mt-1 text-xs text-text-3">{f.help}</p>}
          {errors[f.key] && <p className="mt-1 text-xs text-rose">{errors[f.key]}</p>}
        </div>
      ))}

      {(flow?.links || []).length > 0 && (
        <div className="flex flex-wrap gap-3">
          {(flow.links).map((link, i) => (
            <a
              key={i}
              href={link.href}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-xs text-accent-2 hover:text-accent"
            >
              {link.label} <ExternalLink size={11} />
            </a>
          ))}
        </div>
      )}

      {flow?.test_connection && (
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={handleTest}
            disabled={testing}
            className="inline-flex items-center gap-1.5 text-sm px-3 py-1.5 rounded-md border border-border text-text-2 hover:bg-surface-2 disabled:opacity-50 transition-colors"
          >
            {testing && <Loader size={13} className="animate-spin" />}
            Test Connection
          </button>
          {testResult && (
            <span className={`flex items-center gap-1 text-xs ${testResult.ok ? 'text-emerald' : 'text-rose'}`}>
              {testResult.ok ? <CheckCircle size={13} /> : <XCircle size={13} />}
              {testResult.details || (testResult.ok ? 'Connected' : 'Failed')}
            </span>
          )}
        </div>
      )}

      <div className="flex gap-2 pt-2">
        <Button type="submit" disabled={loading} variant="primary" loading={loading}>
          {flow?.submit_label || 'Connect'}
        </Button>
        <Button type="button" onClick={onCancel} variant="ghost">
          Cancel
        </Button>
      </div>
    </form>
  );
}
