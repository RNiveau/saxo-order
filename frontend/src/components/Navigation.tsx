import { useCallback, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { NavLink, useNavigate } from 'react-router-dom';
import {
  indexesService,
  positionsService,
  type DerivativePositionsResponse,
  type WatchlistItem,
} from '../services/api';
import { isMarketOpen } from '../utils/marketHours';
import { IndexCard } from './IndexCard';
import { PositionsBadge } from './PositionsBadge';
import './Navigation.css';

export function Navigation() {
  const [searchQuery, setSearchQuery] = useState('');
  const [indexes, setIndexes] = useState<WatchlistItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [positions, setPositions] = useState<DerivativePositionsResponse | null>(null);
  const [positionsError, setPositionsError] = useState<string | null>(null);
  const navigate = useNavigate();

  useEffect(() => {
    loadIndexes();

    let intervalId: ReturnType<typeof setInterval> | null = null;
    let lastLoadTime = Date.now();

    const handleVisibilityChange = () => {
      if (!document.hidden) {
        const timeSinceLastLoad = Date.now() - lastLoadTime;
        if (isMarketOpen() && timeSinceLastLoad >= 60000) {
          loadIndexes();
          lastLoadTime = Date.now();
        }
        if (!intervalId) {
          intervalId = setInterval(() => {
            if (isMarketOpen() && !document.hidden) {
              loadIndexes();
              lastLoadTime = Date.now();
            }
          }, 60000);
        }
      } else {
        if (intervalId) {
          clearInterval(intervalId);
          intervalId = null;
        }
      }
    };

    handleVisibilityChange();
    document.addEventListener('visibilitychange', handleVisibilityChange);

    return () => {
      if (intervalId) {
        clearInterval(intervalId);
      }
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, []);

  const latestPositionsRequest = useRef(0);

  const loadPositions = useCallback(async () => {
    const request = ++latestPositionsRequest.current;
    try {
      const data = await positionsService.getDerivativePositions();
      if (request !== latestPositionsRequest.current) {
        return;
      }
      setPositions(data);
      setPositionsError(null);
    } catch (err) {
      if (request !== latestPositionsRequest.current) {
        return;
      }
      setPositions(null);
      setPositionsError(
        axios.isAxiosError(err) && err.response?.data?.detail
          ? String(err.response.data.detail)
          : 'Failed to load positions',
      );
    }
  }, []);

  useEffect(() => {
    const requests = latestPositionsRequest;
    loadPositions();
    const intervalId = setInterval(() => {
      if (!document.hidden) {
        loadPositions();
      }
    }, 60000);
    const handleVisibilityChange = () => {
      if (!document.hidden) {
        loadPositions();
      }
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);

    return () => {
      requests.current += 1;
      clearInterval(intervalId);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [loadPositions]);

  const loadIndexes = async () => {
    try {
      setLoading(true);
      const data = await indexesService.getIndexes();
      setIndexes(data.items);
    } catch (err) {
      console.error('Indexes error:', err);
    } finally {
      setLoading(false);
    }
  };

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (searchQuery.trim()) {
      navigate(`/search?q=${encodeURIComponent(searchQuery.trim())}`);
      setSearchQuery('');
    }
  };

  return (
    <nav className="navigation">
      <div className="nav-container">
        <div className="nav-brand">
          <NavLink to="/">Saxo Order Management</NavLink>
        </div>
        {!loading && indexes.length > 0 && (
          <div className="nav-indexes">
            {indexes.map((index) => (
              <IndexCard key={index.id} item={index} />
            ))}
          </div>
        )}
        <PositionsBadge data={positions} error={positionsError} onRefresh={loadPositions} />
        <form className="nav-search" onSubmit={handleSearchSubmit}>
          <input
            type="text"
            placeholder="Search assets..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="search-input"
          />
          <button type="submit" className="search-button">
            Search
          </button>
        </form>
      </div>
    </nav>
  );
}