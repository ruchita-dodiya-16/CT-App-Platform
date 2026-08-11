import React from 'react';
import { Link } from 'react-router-dom';
import * as Sentry from '@sentry/react';

/**
 * Catches render errors in child components and displays a recovery UI
 * instead of a blank page. Reports to Sentry with component stack.
 */
export class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, info) {
    console.error('[ErrorBoundary]', error, info?.componentStack);
    Sentry.captureException(error, {
      contexts: { react: { componentStack: info?.componentStack } },
    });
  }

  handleReset = () => {
    this.setState({ hasError: false, error: null });
  };

  render() {
    if (this.state.hasError) {
      if (this.props.fallback) {
        return typeof this.props.fallback === 'function'
          ? this.props.fallback({ error: this.state.error, reset: this.handleReset })
          : this.props.fallback;
      }
      return <ErrorFallback error={this.state.error} onReset={this.handleReset} />;
    }
    return this.props.children;
  }
}

export function ErrorFallback({ error, onReset, title = 'Something went wrong' }) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-bg p-8 text-center">
      <img src="/ct_logo_icon.svg" alt="CognitivTrust" className="h-10 w-10 mb-6" />
      <div className="flex h-12 w-12 items-center justify-center rounded-full bg-amber/15 text-amber">
        <svg className="h-6 w-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
        </svg>
      </div>
      <h3 className="mt-4 text-lg font-semibold text-text font-display">{title}</h3>
      <p className="mt-2 max-w-md text-sm text-text-2">
        An unexpected error occurred while rendering this section. You can try again or go back.
      </p>
      {error?.message && (
        <p className="mt-3 max-w-md rounded-md border border-border bg-surface px-4 py-2 text-xs font-mono text-text-3">
          {error.message}
        </p>
      )}
      <div className="mt-5 flex items-center gap-3">
        {onReset && (
          <button
            type="button"
            onClick={onReset}
            className="inline-flex items-center gap-2 rounded-md bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-2 transition-colors"
          >
            <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
            </svg>
            Try again
          </button>
        )}
        <Link
          to="/dashboard"
          className="inline-flex items-center gap-2 rounded-md border border-border px-4 py-2 text-sm font-medium text-text-2 hover:bg-surface-2 transition-colors"
        >
          Back to Dashboard
        </Link>
      </div>
    </div>
  );
}

/**
 * Lightweight boundary for individual items (e.g. finding cards).
 * Shows an inline error instead of crashing the entire list.
 */
export class ItemErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error, info) {
    console.error('[ItemErrorBoundary]', error, info?.componentStack);
    Sentry.captureException(error, {
      level: 'warning',
      contexts: { react: { componentStack: info?.componentStack } },
    });
  }

  render() {
    if (this.state.hasError) {
      return (
        <li className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">
          <svg className="h-5 w-5 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
          </svg>
          <span>This finding could not be displayed due to unexpected data. It is still present in the raw results.</span>
        </li>
      );
    }
    return this.props.children;
  }
}

export default ErrorBoundary;
