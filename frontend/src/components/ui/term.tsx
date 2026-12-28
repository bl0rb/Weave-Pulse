'use client';

import { useEffect, useId, useRef, useState, type ReactNode } from 'react';

const GAP = 8;
const CLOSE_DELAY_MS = 120;

export function Term({ hint, children }: { hint: string; children: ReactNode }) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const tip = useRef<HTMLSpanElement>(null);
  const closing = useRef<ReturnType<typeof setTimeout>>(undefined);
  const [open, setOpen] = useState(false);

  const show = () => {
    clearTimeout(closing.current);
    setOpen(true);
  };
  const hide = () => {
    clearTimeout(closing.current);
    setOpen(false);
  };
  const hideSoon = () => {
    clearTimeout(closing.current);
    closing.current = setTimeout(() => setOpen(false), CLOSE_DELAY_MS);
  };

  useEffect(() => () => clearTimeout(closing.current), []);

  useEffect(() => {
    const element = tip.current;
    if (!open || !element || !trigger.current) return;
    const button = trigger.current;
    element.showPopover?.();
    const place = () => {
      const { clientWidth, clientHeight } = document.documentElement;
      const anchor = button.getBoundingClientRect();
      const box = element.getBoundingClientRect();
      const above = anchor.top - box.height - GAP;
      const visible = anchor.bottom > 0 && anchor.top < clientHeight && anchor.right > 0 && anchor.left < clientWidth;
      element.style.visibility = visible ? 'visible' : 'hidden';
      element.style.top = `${above >= GAP ? above : anchor.bottom + GAP}px`;
      element.style.left = `${Math.max(GAP, Math.min(anchor.left, clientWidth - box.width - GAP))}px`;
    };
    place();
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      setOpen(false);
    };
    const onScroll = () => {
      if (document.activeElement === button) place();
      else setOpen(false);
    };
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!button.contains(target) && !element.contains(target)) setOpen(false);
    };
    document.addEventListener('pointerdown', onPointerDown, { capture: true });
    document.addEventListener('keydown', onKey);
    window.addEventListener('scroll', onScroll, { capture: true, passive: true });
    window.addEventListener('resize', onScroll);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('pointerdown', onPointerDown, { capture: true });
      window.removeEventListener('scroll', onScroll, { capture: true });
      window.removeEventListener('resize', onScroll);
      element.hidePopover?.();
    };
  }, [open]);

  return (
    <>
      <button
        ref={trigger}
        type="button"
        className="pulse-term"
        aria-describedby={id}
        onPointerEnter={(event) => {
          if (event.pointerType !== 'touch') show();
        }}
        onPointerLeave={(event) => {
          if (event.pointerType !== 'touch') hideSoon();
        }}
        onFocus={show}
        onBlur={hide}
        onClick={show}
      >
        {children}
      </button>
      <span
        ref={tip}
        id={id}
        role="tooltip"
        popover="manual"
        data-open={open || undefined}
        className="pulse-term-tip"
        onPointerEnter={show}
        onPointerLeave={hideSoon}
      >
        {hint}
      </span>
    </>
  );
}
