import { useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { useNavigate } from 'react-router-dom';
import {
  positionsService,
  type DerivativePosition,
  type DerivativePositionsResponse,
} from '../services/api';
import { PositionsPanel, STANDALONE_STOP_WARNING, type RowMessage } from './PositionsPanel';
import './PositionsBadge.css';

interface PositionsBadgeProps {
  data: DerivativePositionsResponse | null;
  error: string | null;
  onRefresh: () => Promise<void>;
}

const formatPnl = (value: number, currency: string) =>
  `${value >= 0 ? '+' : ''}${value.toLocaleString('en-US', {
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  })} ${currency}`;

export function PositionsBadge({ data, error, onRefresh }: PositionsBadgeProps) {
  const [open, setOpen] = useState(false);
  const [pendingIds, setPendingIds] = useState<Set<string>>(new Set());
  const [rowMessages, setRowMessages] = useState<Record<string, RowMessage>>({});
  const navigate = useNavigate();
  const dropdownRef = useRef<HTMLDivElement>(null);
  const inFlight = useRef<Set<string>>(new Set());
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

  useEffect(() => {
    if (open) {
      dropdownRef.current?.focus();
    }
  }, [open]);

  const setRowMessage = (id: string, message: RowMessage) =>
    setRowMessages((messages) => ({ ...messages, [id]: message }));

  const handleBreakEven = async (position: DerivativePosition) => {
    const id = position.net_position_id;
    if (inFlight.current.has(id)) {
      return;
    }
    inFlight.current.add(id);
    setPendingIds((ids) => new Set(ids).add(id));
    setRowMessages((messages) => {
      const next = { ...messages };
      delete next[id];
      return next;
    });
    try {
      const result = await positionsService.moveToBreakEven(id);
      const text =
        result.stop.previous_price === null
          ? `Stop created at ${result.break_even_price}`
          : `Stop moved to ${result.break_even_price}`;
      setRowMessage(id, {
        tone: 'success',
        text: result.standalone_stop_created ? `${text}. ${STANDALONE_STOP_WARNING}` : text,
      });
    } catch (err) {
      setRowMessage(id, {
        tone: 'error',
        text:
          axios.isAxiosError(err) && err.response?.data?.detail
            ? String(err.response.data.detail)
            : 'Break-even failed',
      });
    } finally {
      inFlight.current.delete(id);
      setPendingIds((ids) => {
        const next = new Set(ids);
        next.delete(id);
        return next;
      });
      await onRefresh();
    }
  };

  const handleSelectAsset = (position: DerivativePosition) => {
    setOpen(false);
    navigate(`/asset/${encodeURIComponent(position.symbol)}?exchange=${position.exchange}`, {
      state: { description: position.description },
    });
  };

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
        <div
          className="positions-dropdown"
          id="positions-dropdown"
          role="dialog"
          aria-label="Derivatives positions"
          tabIndex={-1}
          ref={dropdownRef}
        >
          <PositionsPanel
            positions={data.positions}
            currency={data.currency}
            updatedAt={data.updated_at}
            pendingIds={pendingIds}
            rowMessages={rowMessages}
            onBreakEven={handleBreakEven}
            onSelectAsset={handleSelectAsset}
          />
        </div>
      )}
    </div>
  );
}
