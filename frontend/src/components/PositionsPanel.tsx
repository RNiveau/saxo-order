import { Fragment } from 'react';
import type { DerivativePosition } from '../services/api';
import './PositionsPanel.css';

export interface RowMessage {
  tone: 'success' | 'error';
  text: string;
}

export const STANDALONE_STOP_WARNING =
  'Creates a standalone stop: cancel it manually if you close the position by another order';

interface PositionsPanelProps {
  positions: DerivativePosition[];
  currency: string;
  updatedAt: string;
  pendingIds: Set<string>;
  rowMessages: Record<string, RowMessage>;
  onBreakEven: (position: DerivativePosition) => void;
  onSelectAsset: (position: DerivativePosition) => void;
}

const formatNumber = (value: number, decimals: number) =>
  value.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });

const formatSigned = (value: number, decimals: number) =>
  `${value >= 0 ? '+' : ''}${formatNumber(value, decimals)}`;

interface ActionCellProps {
  position: DerivativePosition;
  pending: boolean;
  onBreakEven: (position: DerivativePosition) => void;
}

function ActionCell({ position, pending, onBreakEven }: ActionCellProps) {
  if (position.status === 'protected') {
    return <span className="positions-badge-be protected">✓BE</span>;
  }
  const eligible = position.status === 'eligible';
  const title = !eligible
    ? (position.status_reason ?? '')
    : position.creates_standalone_stop
      ? `Stop to ${position.break_even_price}. ${STANDALONE_STOP_WARNING}`
      : `Stop to ${position.break_even_price}`;
  return (
    <button
      type="button"
      className={`positions-be-button${position.creates_standalone_stop && eligible ? ' standalone' : ''}`}
      disabled={!eligible || pending}
      title={title}
      aria-label={`Move ${position.description} stop to break-even. ${title}`}
      onClick={() => onBreakEven(position)}
    >
      {pending ? <span className="positions-spinner" aria-hidden="true" /> : 'BE'}
    </button>
  );
}

export function PositionsPanel({
  positions,
  currency,
  updatedAt,
  pendingIds,
  rowMessages,
  onBreakEven,
  onSelectAsset,
}: PositionsPanelProps) {
  if (positions.length === 0) {
    return <div className="positions-panel-empty">No open position</div>;
  }

  return (
    <div className="positions-panel">
      <div className="positions-panel-header">
        <span>Derivatives positions</span>
        <span className="positions-panel-updated">
          updated {new Date(updatedAt).toLocaleTimeString()}
        </span>
      </div>
      <div className="positions-panel-scroll">
        <table className="positions-table">
          <thead>
            <tr>
              <th>Instrument</th>
              <th>Dir.</th>
              <th>Size</th>
              <th>Entry</th>
              <th>Last</th>
              <th>P&amp;L</th>
              <th>Stop</th>
              <th>BE</th>
            </tr>
          </thead>
          <tbody>
            {positions.map((position) => {
              const pnlClass = position.pnl_account_currency >= 0 ? 'positive' : 'negative';
              const message = rowMessages[position.net_position_id];
              return (
                <Fragment key={position.net_position_id}>
                  <tr>
                    <td className="positions-instrument">
                      <button
                        type="button"
                        className="positions-asset-link"
                        onClick={() => onSelectAsset(position)}
                      >
                        {position.description}
                      </button>
                    </td>
                    <td>
                      <span className={`positions-direction ${position.direction === 'Buy' ? 'long' : 'short'}`}>
                        {position.direction === 'Buy' ? 'LONG' : 'SHORT'}
                      </span>
                    </td>
                    <td>{position.amount}</td>
                    <td>{formatNumber(position.average_open_price, position.decimals)}</td>
                    <td>{formatNumber(position.current_price, position.decimals)}</td>
                    <td className={pnlClass}>
                      {formatSigned(position.pnl_points, position.decimals)} pts{' '}
                      {formatSigned(position.pnl_account_currency, 2)} {currency}
                    </td>
                    <td>
                      {position.stop_prices.length === 0
                        ? 'No stop'
                        : position.stop_prices
                            .map((price) => formatNumber(price, position.decimals))
                            .join(', ')}
                    </td>
                    <td>
                      <ActionCell
                        position={position}
                        pending={pendingIds.has(position.net_position_id)}
                        onBreakEven={onBreakEven}
                      />
                    </td>
                  </tr>
                  {message && (
                    <tr className="positions-message-row">
                      <td colSpan={8} className={`positions-message ${message.tone}`} role="status">
                        {message.text}
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
