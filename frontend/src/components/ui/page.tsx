import type { ReactNode } from 'react';

export function Page({
  title,
  description,
  eyebrow,
  actions,
  children,
}: {
  title: string;
  description?: ReactNode;
  eyebrow?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <main id="main-content" className="portal-page">
      <header className="portal-header">
        <div>
          {eyebrow && <p className="portal-eyebrow">{eyebrow}</p>}
          <h1>{title}</h1>
          {description && <p className="portal-description">{description}</p>}
        </div>
        {actions && <div className="portal-actions gap-2">{actions}</div>}
      </header>
      {children}
    </main>
  );
}

export function Panel({
  title,
  hint,
  actions,
  children,
}: {
  title?: string;
  hint?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="portal-panel" aria-label={title}>
      {title && (
        <div className="portal-section-heading">
          <div>
            <h2>{title}</h2>
            {hint && <p className="mt-0.5 text-[13px] text-[var(--muted)]">{hint}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export function Facts({ items }: { items: { key: string; label: ReactNode; value: ReactNode }[] }) {
  return (
    <dl className="pulse-facts">
      {items.map(({ key, label, value }) => (
        <div key={key}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}
