/* Public live scores, mounted alongside the existing dashboard without replacing it. */
import React, {useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';

const rawBase = (import.meta.env.VITE_API_URL || import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api').replace(/\/$/, '');
const apiBase = rawBase.endsWith('/api') ? rawBase : rawBase + '/api';
const wsBase = apiBase.replace(/^http/, 'ws').replace(/\/api$/, '');

export function LiveScores() {
  const [matches, setMatches] = useState([]);
  const [error, setError] = useState('');
  const [expanded, setExpanded] = useState(true);
  useEffect(() => {
    let active = true;
    let socket;
    const load = async () => {
      try {
        const response = await fetch(`${apiBase}/football/scores`);
        if (response.status === 503) { if (active) {setError('Live provider sync is not enabled'); setMatches([]);} return; }
        if (!response.ok) throw new Error(`Live score request failed (${response.status})`);
        const data = await response.json();
        if (active) {setMatches(data); setError('');}
      } catch (err) { if (active) setError(err.message); }
    };
    load();
    const timer = setInterval(load, 30000);
    try { socket = new WebSocket(`${wsBase}/ws/live`); socket.onmessage = load; } catch (_) { /* Polling remains active. */ }
    return () => { active = false; clearInterval(timer); if (socket) socket.close(); };
  }, []);
  // Non-blocking display: existing administration and navigation remain intact.
  return <aside aria-label="API-Football live scores" style={{position:'fixed',right:12,bottom:12,width:'min(340px,calc(100vw - 24px))',maxHeight:'45vh',overflow:'auto',zIndex:1000,background:'#102c30',color:'#fff',border:'1px solid #4f9796',borderRadius:12,padding:12,boxShadow:'0 4px 22px #0005',fontFamily:'system-ui,sans-serif',fontSize:13}}>
    <button onClick={() => setExpanded(v => !v)} aria-expanded={expanded} style={{width:'100%',background:'transparent',color:'inherit',border:0,textAlign:'left',cursor:'pointer',fontWeight:700}}>⚽ Live scores {expanded ? '▾' : '▸'}</button>
    {expanded && (error ? <p role="status">{error}</p> : matches.length === 0 ? <p>Awaiting linked fixtures. Existing match results remain available in Matches.</p> : <div>{matches.map(m => <div key={m.id} style={{borderTop:'1px solid #4f9796',padding:'8px 0'}}><div>{m.home} {m.home_score ?? '–'} : {m.away_score ?? '–'} {m.away}</div><small>{m.status}{m.manual_lock ? ' · Manually managed' : ''}</small></div>)}</div>)}
  </aside>;
}

function mount() {
  if (document.getElementById('football-live-widget')) return;
  const node = document.createElement('div');
  node.id = 'football-live-widget';
  document.body.appendChild(node);
  createRoot(node).render(<LiveScores/>);
}
if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount, {once:true});
  else mount();
}
