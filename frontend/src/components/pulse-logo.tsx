import { cn } from '@/lib/utils';

export function PulseLogo({ className, animation }: { className?: string; animation?: 'loop' | 'finite' }) {
  return (
    <svg
      viewBox="0 0 64 64"
      className={cn('weave-logo', animation && `weave-logo--${animation}`, className)}
      aria-hidden="true"
    >
      <rect width="64" height="64" rx="15" fill="#0f8a64" />
      <g fill="#bfe7d4">
        <rect x="12" y="8" width="8" height="48" rx="4" />
        <rect x="28" y="8" width="8" height="48" rx="4" />
        <rect x="44" y="8" width="8" height="48" rx="4" />
      </g>
      <g fill="#f7fcf9" className="weave-weft">
        <rect data-row="0" x="8" y="10" width="48" height="8" rx="4" />
        <rect data-row="2" x="8" y="46" width="48" height="8" rx="4" />
      </g>
      <g fill="#bfe7d4" className="weave-knots">
        <rect data-row="0" x="12" y="10" width="8" height="8" />
        <rect data-row="0" x="44" y="10" width="8" height="8" />
        <rect data-row="2" x="12" y="46" width="8" height="8" />
        <rect data-row="2" x="44" y="46" width="8" height="8" />
      </g>
      <g fill="none" strokeLinecap="round" strokeLinejoin="round" className="pulse-thread">
        <path pathLength="1" d="M10 32H21L27 23L37 41L43 32H54" stroke="#0f8a64" strokeWidth="11" />
        <path pathLength="1" d="M10 32H21L27 23L37 41L43 32H54" stroke="#f7fcf9" strokeWidth="6.5" />
      </g>
    </svg>
  );
}
