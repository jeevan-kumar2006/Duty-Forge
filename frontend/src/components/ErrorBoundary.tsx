import React from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';

interface ErrorBoundaryState {
  hasError: boolean;
  error: Error | null;
  componentStack: string | null;
}

export class ErrorBoundary extends React.Component<
  { children: React.ReactNode },
  ErrorBoundaryState
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, error: null, componentStack: null };
  }

  static getDerivedStateFromError(error: Error): Partial<ErrorBoundaryState> {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    console.error('Duty Forge render error:', error, info.componentStack);
    this.setState({ componentStack: info.componentStack ?? null });
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen bg-slate-100 flex items-center justify-center p-6">
          <div className="max-w-2xl w-full bg-white border border-rose-200 rounded-xl shadow-lg p-6 space-y-4">
            <div className="flex items-center gap-3 text-rose-700">
              <AlertTriangle className="w-6 h-6 shrink-0" />
              <div>
                <h1 className="text-lg font-bold">UI Render Error</h1>
                <p className="text-xs text-slate-600">
                  A runtime error occurred while rendering this view. Reload or inspect the details below.
                </p>
              </div>
            </div>

            <div className="bg-rose-50 border border-rose-200 rounded-md p-3 text-xs font-mono text-rose-900 break-words">
              {this.state.error?.message || String(this.state.error)}
            </div>

            {(this.state.error?.stack || this.state.componentStack) && (
              <details open className="text-xs">
                <summary className="cursor-pointer font-semibold text-slate-700 mb-1">
                  Stack trace
                </summary>
                <pre className="bg-slate-900 text-slate-100 rounded-md p-3 overflow-x-auto max-h-64 text-[11px] leading-relaxed">
                  {this.state.error?.stack}
                  {this.state.componentStack ? `\nComponent Stack:${this.state.componentStack}` : ''}
                </pre>
              </details>
            )}

            <div className="flex items-center gap-2 pt-2">
              <button
                onClick={() => window.location.reload()}
                className="inline-flex items-center gap-1.5 rounded-md bg-navy-900 hover:bg-navy-800 text-white px-4 py-2 text-xs font-semibold"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                Reload App
              </button>
              <button
                onClick={() => this.setState({ hasError: false, error: null, componentStack: null })}
                className="rounded-md border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 px-4 py-2 text-xs font-semibold"
              >
                Try Recover
              </button>
            </div>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}
