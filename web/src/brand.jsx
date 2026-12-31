import { Activity, ArrowUpRight } from 'lucide-react';
import { Link } from 'react-router-dom';

export function Brand({ to = '/' }) {
  return <Link className="brand" to={to}><span className="brand-mark"><Activity size={20} aria-hidden="true" /></span>TickState</Link>;
}

export function DocsLink({ children = 'API reference', className = '' }) {
  return <a className={className} href="/docs" target="_blank" rel="noreferrer">{children}<ArrowUpRight size={15} aria-hidden="true" /></a>;
}

const samples = [0.52, 0.46, 0.55, 0.28, 0.39, 0.23, 0.29, 0.43, 0.38, 0.31, 0.46, 0.87, 0.63, 0.44, 0.47, 0.3, 0.38, 0.27, 0.39, 0.53, 0.39, 0.77, 0.56, 0.42, 0.35, 0.4];

export function ScoreIllustration() {
  return (
    <figure className="signal">
      <figcaption><span><Activity size={16} aria-hidden="true" /> Risk score</span><span>Example transactions</span></figcaption>
      <div className="plot">
        <div className="threshold"><span>Review threshold</span></div>
        <div className="samples" aria-hidden="true">
          {samples.map((value, index) => <i key={index} className={value > 0.7 ? 'flagged' : ''} style={{ '--height': `${value * 100}%` }} />)}
        </div>
      </div>
      <div className="plot-legend"><span><i /> Below threshold</span><span><i /> Flagged for review</span></div>
    </figure>
  );
}
