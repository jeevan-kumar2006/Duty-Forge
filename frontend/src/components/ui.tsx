import React, { useEffect, useId, useRef } from 'react';
import { X } from 'lucide-react';

export type BadgeTone = 'neutral' | 'success' | 'warning' | 'danger' | 'info' | 'navy' | 'brass';

const TONE_MAP: Record<BadgeTone, string> = {
  neutral: 'bg-slate-100 text-slate-700 border-slate-200',
  success: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  warning: 'bg-amber-50 text-amber-900 border-amber-300',
  danger: 'bg-rose-50 text-rose-800 border-rose-200',
  info: 'bg-sky-50 text-sky-900 border-sky-200',
  navy: 'bg-navy-900 text-white border-navy-800',
  brass: 'bg-brass-100 text-brass-700 border-brass-300',
};

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

function useDialogA11y(open: boolean, onClose: () => void) {
  const panelRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const panel = panelRef.current;

    const focusTimer = window.requestAnimationFrame(() => {
      if (!panel) return;
      const first = panel.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      (first ?? panel).focus();
    });

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        onCloseRef.current();
        return;
      }
      if (e.key === 'Tab' && panel) {
        const focusables = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR));
        if (focusables.length === 0) {
          e.preventDefault();
          panel.focus();
          return;
        }
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      window.cancelAnimationFrame(focusTimer);
      document.removeEventListener('keydown', handleKeyDown);
      previouslyFocused?.focus?.();
    };
  }, [open]);

  return panelRef;
}

export const Badge: React.FC<{
  children: React.ReactNode;
  tone?: BadgeTone;
  className?: string;
}> = ({ children, tone = 'neutral', className = '' }) => (
  <span
    className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-xs font-medium leading-4 whitespace-nowrap ${TONE_MAP[tone]} ${className}`}
  >
    {children}
  </span>
);

export const Card: React.FC<{
  title?: React.ReactNode;
  subtitle?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  bodyClassName?: string;
}> = ({ title, subtitle, actions, children, className = '', bodyClassName = 'p-4' }) => (
  <div className={`bg-white border border-slate-200 rounded-xl shadow-sm ${className}`}>
    {(title || actions) && (
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 border-b border-slate-100">
        <div>
          {title && <h3 className="text-sm font-semibold text-navy-900">{title}</h3>}
          {subtitle && <p className="text-xs text-slate-600 mt-0.5">{subtitle}</p>}
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </div>
    )}
    <div className={bodyClassName}>{children}</div>
  </div>
);

export const StatTile: React.FC<{
  label: string;
  value: string | number;
  hint?: string;
  tone?: 'default' | 'success' | 'warning' | 'danger' | 'navy';
  icon?: React.ReactNode;
}> = ({ label, value, hint, tone = 'default', icon }) => {
  const accent =
    tone === 'success'
      ? 'border-emerald-200 bg-emerald-50/30'
      : tone === 'warning'
        ? 'border-amber-200 bg-amber-50/30'
        : tone === 'danger'
          ? 'border-rose-200 bg-rose-50/30'
          : tone === 'navy'
            ? 'border-navy-200 bg-navy-50/30'
            : 'border-slate-200 bg-white';
  return (
    <div className={`border ${accent} rounded-xl p-3.5 shadow-sm`}>
      <div className="flex items-start justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-slate-600">{label}</span>
        {icon && <span className="text-slate-600" aria-hidden="true">{icon}</span>}
      </div>
      <div className="text-2xl font-bold text-navy-900 tabular-nums mt-1 leading-none">{value}</div>
      {hint && <div className="text-xs text-slate-600 mt-1.5">{hint}</div>}
    </div>
  );
};

export const Modal: React.FC<{
  open: boolean;
  onClose: () => void;
  title: React.ReactNode;
  subtitle?: string;
  widthClass?: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
}> = ({ open, onClose, title, subtitle, widthClass = 'max-w-xl', children, footer }) => {
  const titleId = useId();
  const panelRef = useDialogA11y(open, onClose);
  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-[1px] p-4 no-print"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={`bg-white rounded-xl shadow-2xl border border-slate-200 w-full ${widthClass} max-h-[90vh] flex flex-col outline-none`}
      >
        <div className="flex items-start justify-between gap-3 px-5 py-4 border-b border-slate-200">
          <div>
            <h2 id={titleId} className="text-base font-semibold text-navy-900">
              {title}
            </h2>
            {subtitle && <p className="text-xs text-slate-600 mt-0.5">{subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="min-w-[36px] min-h-[36px] inline-flex items-center justify-center rounded-md text-slate-600 hover:text-slate-900 hover:bg-slate-100"
            aria-label="Close dialog"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="p-5 overflow-y-auto flex-1">{children}</div>
        {footer && (
          <div className="px-5 py-3 bg-slate-50 border-t border-slate-200 rounded-b-xl flex items-center justify-end gap-2">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
};

export const Drawer: React.FC<{
  open: boolean;
  onClose: () => void;
  title: React.ReactNode;
  subtitle?: string;
  children: React.ReactNode;
}> = ({ open, onClose, title, subtitle, children }) => {
  const titleId = useId();
  const panelRef = useDialogA11y(open, onClose);
  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-[1px] no-print"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="bg-white w-full max-w-lg h-full shadow-2xl border-l border-slate-200 flex flex-col outline-none"
      >
        <div className="flex items-start justify-between gap-3 px-5 py-4 border-b border-slate-200 bg-navy-900 text-white">
          <div>
            <h2 id={titleId} className="text-sm font-semibold">
              {title}
            </h2>
            {subtitle && <p className="text-xs text-navy-100 mt-0.5">{subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="min-w-[36px] min-h-[36px] inline-flex items-center justify-center rounded text-navy-100 hover:text-white hover:bg-navy-800"
            aria-label="Close drawer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="p-5 overflow-y-auto flex-1 space-y-4">{children}</div>
      </div>
    </div>
  );
};

export interface TabItem<K extends string = string> {
  key: K;
  label: string;
  icon?: React.ReactNode;
  badge?: number;
}

export function Tabs<K extends string>({
  items,
  activeKey,
  onChange,
  ariaLabel = 'Workspace sections',
  className = '',
}: {
  items: TabItem<K>[];
  activeKey: K;
  onChange: (key: K) => void;
  ariaLabel?: string;
  className?: string;
}) {
  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const idx = items.findIndex((i) => i.key === activeKey);
    if (idx === -1) return;
    let next = idx;
    if (e.key === 'ArrowRight') next = (idx + 1) % items.length;
    else if (e.key === 'ArrowLeft') next = (idx - 1 + items.length) % items.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = items.length - 1;
    else return;
    e.preventDefault();
    onChange(items[next].key);
    const buttons = e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]');
    buttons[next]?.focus();
  };

  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      onKeyDown={handleKeyDown}
      className={`flex flex-wrap gap-1.5 ${className}`}
    >
      {items.map((item) => {
        const selected = activeKey === item.key;
        return (
          <button
            key={item.key}
            type="button"
            role="tab"
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.key)}
            className={`inline-flex items-center gap-1.5 px-3 min-h-[36px] rounded-md text-xs font-semibold transition-colors ${
              selected
                ? 'bg-navy-900 text-white'
                : 'bg-white border border-slate-200 text-slate-700 hover:bg-slate-50'
            }`}
          >
            {item.icon}
            {item.label}
            {item.badge !== undefined && (
              <span className="ml-0.5 rounded-full bg-amber-600 text-white text-xs px-1.5 tabular-nums leading-4">
                {item.badge}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

export const Button: React.FC<
  React.ButtonHTMLAttributes<HTMLButtonElement> & {
    variant?: 'primary' | 'secondary' | 'danger' | 'ghost' | 'success';
    size?: 'sm' | 'md';
  }
> = ({ variant = 'secondary', size = 'md', className = '', ...props }) => {
  const styles = {
    primary: 'bg-navy-900 text-white hover:bg-navy-800 border-navy-900 disabled:bg-navy-400',
    secondary: 'bg-white text-slate-700 hover:bg-slate-50 border-slate-300 disabled:text-slate-400',
    danger: 'bg-rose-700 text-white hover:bg-rose-800 border-rose-700 disabled:bg-rose-300',
    success: 'bg-emerald-700 text-white hover:bg-emerald-800 border-emerald-700 disabled:bg-emerald-300',
    ghost: 'bg-transparent text-slate-700 hover:bg-slate-100 border-transparent',
  };
  const sizes = {
    sm: 'px-2.5 min-h-[32px] py-1 text-xs rounded',
    md: 'px-3.5 min-h-[36px] py-1.5 text-xs font-medium rounded-md',
  };
  return (
    <button
      className={`inline-flex items-center justify-center gap-1.5 border font-medium transition-colors disabled:cursor-not-allowed ${styles[variant]} ${sizes[size]} ${className}`}
      {...props}
    />
  );
};
