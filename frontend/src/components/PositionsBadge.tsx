import { useEffect, useRef, useState } from 'react';
import type { DerivativePositionsResponse } from '../services/api';
import { PositionsPanel } from './PositionsPanel';
import './PositionsBadge.css';

interface PositionsBadgeProps {
  data: DerivativePositionsResponse | null;
  error: string | null;
}

const formatPnl = (value: number, currency: string) =>
  `${value >= 0 ? '+' : ''}${value.toLocaleString('en-US', {
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  })} ${currency}`;

export function PositionsBadge({ data, error }: PositionsBadgeProps) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    const handleClick = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
        toggleRef.current?.focus();
      }
    };
    document.addEventListener('mousedown', handleClick);
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('mousedown', handleClick);
      document.removeEventListener('keydown', handleKey);
    };
  }, [open]);

  if (error) {
    return (
      <div
        className="positions-pill unavailable"
        title={error}
        tabIndex={0}
        role="status"
        aria-label={`Positions unavailable: ${error}`}
      >
        <span className="positions-dot" />
        Positions unavailable
      </div>
    );
  }

  if (!data) {
    return null;
  }

  const count = data.positions.length;
  const tone = count === 0 ? 'neutral' : data.total_pnl >= 0 ? 'positive' : 'negative';

  return (
    <div className="positions-badge" ref={containerRef}>
      <button
        ref={toggleRef}
        type="button"
        className={`positions-pill ${tone}`}
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-haspopup="dialog"
        aria-controls="positions-dropdown"
      >
        <span className="positions-dot" />
        {count === 0 ? (
          'No position'
        ) : (
          <>
            {count} position{count > 1 ? 's' : ''}
            <span className="positions-pill-pnl">{formatPnl(data.total_pnl, data.currency)}</span>
          </>
        )}
        <span className="positions-pill-caret">▾</span>
      </button>
      {open && (
        <div className="positions-dropdown" id="positions-dropdown" role="dialog" aria-label="Derivatives positions">
          <PositionsPanel
            positions={data.positions}
            currency={data.currency}
            updatedAt={data.updated_at}
          />
        </div>
      )}
    </div>
  );
}
