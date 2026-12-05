import type { DerivativePosition } from '../services/api';
import './PositionsPanel.css';

interface PositionsPanelProps {
  positions: DerivativePosition[];
  currency: string;
  updatedAt: string;
}

const formatNumber = (value: number, decimals: number) =>
  value.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });

const formatSigned = (value: number, decimals: number) =>
  `${value >= 0 ? '+' : ''}${formatNumber(value, decimals)}`;

function StatusCell({ position }: { position: DerivativePosition }) {
  if (position.status === 'protected') {
    return <span className="positions-badge-be protected">✓BE</span>;
  }
  if (position.status === 'eligible') {
    return (
      <span className="positions-badge-be eligible" title={`BE at ${position.break_even_price}`}>
        BE ready
      </span>
    );
  }
  return (
    <span className="positions-badge-be not-eligible" title={position.status_reason ?? ''}>
      —
    </span>
  );
}

export function PositionsPanel({ positions, currency, updatedAt }: PositionsPanelProps) {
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
              return (
                <tr key={position.net_position_id}>
                  <td className="positions-instrument">{position.description}</td>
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
                    <StatusCell position={position} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
