import { BookMarked } from 'lucide-react';
import type { FinishedPost } from '../types';

interface FinishedCopyRailProps {
  finished: FinishedPost[];
  notice: string;
}

export function FinishedCopyRail({ finished, notice }: FinishedCopyRailProps) {
  return (
    <footer className="finished-rail">
      <div className="rail-notice">
        <BookMarked size={17} />
        <span>{notice}</span>
      </div>
      <div className="finished-list">
        {finished.map((item) => (
          <div key={item.id} className="finished-item">
            <div>
              <strong>{item.title}</strong>
              <p>{item.body.slice(0, 42)}...</p>
            </div>
            <span className="platform-badge">{item.platform}</span>
            <span className={`mini-risk risk-${item.risk_level}`}>{item.score}</span>
          </div>
        ))}
      </div>
    </footer>
  );
}
