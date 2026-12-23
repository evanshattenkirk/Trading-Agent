/* Pure helpers for the dashboard, kept out of app.js so tests/web can run them under node. */
(function (root) {
  const ctDay = (ts) => new Date(ts * 1000).toLocaleDateString('en-CA', { timeZone: 'America/Chicago' });
  const ctHm = (ts) => new Date(ts * 1000).toLocaleTimeString('en-US', { timeZone: 'America/Chicago', hour: '2-digit', minute: '2-digit', hour12: false });

  // Every book's day combined (Evan, 2026-10-02). Book A's numbers live in the risk state, not its book row.
  // Each loss limit stays per book: A's -$400 halts A only, F1 and F2 have their own (HANDOFF section 9).
  function riskTotals(risk, books) {
    const rows = (books && books.length ? books : [{ book: 'A' }]).map((b) => (b.book === 'A' && risk
      ? { book: 'A', day_pnl: risk.day_pnl || 0, wins: risk.wins || 0, losses: risk.losses || 0, daily_loss: risk.max_daily_loss }
      : b));
    const sum = (k) => rows.reduce((a, b) => a + (b[k] || 0), 0);
    return {
      realized: sum('day_pnl'), wins: sum('wins'), losses: sum('losses'), closed: sum('wins') + sum('losses'),
      limits: rows.filter((b) => b.daily_loss).map((b) => ({ book: b.book, used: Math.max(0, -(b.day_pnl || 0)), max: Math.abs(b.daily_loss) })),
    };
  }

  // A blackout whose window has ended is history; it no longer belongs on the risk panel.
  const liveBlackouts = (blackouts, now) => (blackouts || []).filter((b) => b.end > now);

  // Only trades on the charted underlying get chart markers (no BAC calendar arrows on SPY).
  const onChart = (p, symbol) => new RegExp('^' + symbol + '[0-9 ]').test(p.occ || p.contract || '');

  // A trade opened on an earlier session day (an E calendar) shows its day too.
  const openLabel = (ts, day) => (ts == null ? '' : ctDay(ts) === day ? ctHm(ts)
    : `${new Date(ts * 1000).toLocaleDateString('en-US', { timeZone: 'America/Chicago', weekday: 'short' })} ${ctHm(ts)}`);

  // The 144t bar a fill at `ts` belongs to: the first bar that ends at or after it. None when the fill is older than
  // the first bar kept (the 4000-bar window rolls past the morning) or newer than the last, so no marker lands on a
  // wrong bar.
  function bar144(bars, ts) {
    if (!bars || !bars.length) return null;
    let lo = 0, hi = bars.length - 1;
    if (bars[hi].end < ts || ts < bars[0].t) return null;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (bars[mid].end >= ts) hi = mid; else lo = mid + 1; }
    return bars[lo];
  }

  // The first and last bars a zone (start to end, epoch s) overlaps, on any timeframe; null when it overlaps none.
  function zoneSpan(bars, start, end) {
    const i = (bars || []).findIndex((b) => b.end > start);
    if (i < 0) return null;
    let j = bars.length - 1;
    while (j >= i && bars[j].t >= end) j--;
    return j < i ? null : [bars[i], bars[j]];
  }

  // What was active when book A entered (agentdesk/setups.py's tag): shown and logged, never used. Empty without a tag.
  function setupNote(g) {
    if (!g) return '';
    const z = g.zone && g.zone.map((x) => Number(x).toFixed(2)).join('–');
    return [
      g.mb ? `momentum break ${g.mb_age_min ? g.mb_age_min + ' min ago' : 'just now'}` : null,
      g.fvg && z ? (g.in_zone ? `inside FVG ${z}` : `FVG ${z} active`) : null,
    ].filter(Boolean).join(' · ') || 'no momentum break or FVG active';
  }

  // Book A's exit plan: the one the engine built for this position (a next-trade tweak gives it its own), else today's
  // config (a saved session from before positions carried their plan).
  function exitPlan(pos, exits) {
    if (pos && pos.plan) return pos.plan;
    const x = exits && exits[pos && pos.setup === 'SWING' ? 'swing' : 'scalp'];
    return x ? { stop_pct: exits.stop_loss_pct, trail_pct: x.runner_trail_pct, exit_on_cross_back: x.exit_on_cross_back,
      scale_outs: x.scale_outs || [], time_stop_min: x.time_stop_min } : null;
  }
  const pct = (x) => Math.round(x * 100);
  const exitPlanText = (pl) => [
    pl.stop_pct != null ? `stop −${pct(pl.stop_pct)}%` : null,
    pl.exit_on_cross_back ? `${pl.exit_on_cross_back} cross-back` : null,
    (pl.scale_outs || []).length ? 'scale ' + pl.scale_outs.map((s) => `${pct(s.fraction)}% at +${pct(s.at)}%`).join(', ') : null,
    pl.trail_pct != null ? `runner trails ${pct(pl.trail_pct)}% off peak` : null,
    pl.time_stop_min != null ? `time stop ${pl.time_stop_min}m` : null,
  ].filter(Boolean).join(' · ');

  const rsiBand = (strategy) => { const r = (strategy && strategy.rsi) || {}; return `${r.lower ?? 30}–${r.upper ?? 70}`; };

  // The after-hours review server's /config.js (python -m agentdesk review); the engine's says source 'ws'.
  const isReviewConfig = (text) => /source:\s*['"]review['"]/.test(text || '');

  // The 0DTE quote recorder's health (review I8) from the engine's snapshot and 'recorder' events. Hidden (null)
  // without a state, in the simulator and on the review page, where a saved state would read as live.
  const REC = {
    ok: ['REC', 'pill good', 'Quote recorder writing'],
    engine: ['REC', 'pill warn', "The engine's own recorder is writing (the standalone recorder isn't)"],
    down: ['REC DOWN', 'pill bad', 'No 0DTE quotes recorded in market hours. Check ~/.agentdesk/recorder/recorder.log; Robinhood may need a sign-in'],
    idle: ['REC', 'pill', 'Market closed'],
  };
  function recorderPill(r, source) {
    const m = r && source === 'ws' ? REC[r.state] : null;
    if (!m) return null;
    const ago = r.age == null ? 'no quotes written yet' : `last quotes ${r.age < 120 ? r.age + ' s' : Math.floor(r.age / 60) + ' min'} ago`;
    return { text: m[0], cls: m[1], title: `${m[2]}; ${ago}` };
  }

  // The Manager button (2026-10-27): coloured by the worst check from /api/health, counting the amber and red rows.
  // Hidden (null) without a report (the simulator, the demo).
  function managerPill(rep) {
    if (!rep || !rep.checks) return null;
    const bad = rep.checks.filter((c) => c.state === 'bad' || c.state === 'warn');
    const tone = { ok: 'good', warn: 'warn', bad: 'bad' }[rep.state];
    return {
      text: bad.length ? `MANAGER ${bad.length}` : 'MANAGER',
      cls: 'pill mgr' + (tone ? ' ' + tone : ''),
      title: bad.length ? `${bad.length} need attention: ${bad.map((c) => c.name).join(', ')}` : 'All checks green',
    };
  }

  // A book's P&L today (not book A's): closed plus open, less what positions held overnight had made by the last
  // close. Realized P&L and the loss limits still count a trade's whole result on the day it closes.
  function bookToday(k, books, combos) {
    const b = (books || []).find((x) => x.book === k) || {};
    return (b.day_pnl || 0) - (b.carried || 0) + combos.filter((p) => p.book === k)
      .reduce((a, p) => a + (p.total_pnl ?? (p.unrealized || 0) - (p.fees || 0)) - (p.carried || 0), 0);
  }

  // Books that hold whole shares (F: journal rows from before F1), and how an opening reads in the feed.
  const isShares = (p) => p.book === 'F1' || p.book === 'F' || p.book === 'M';
  const openedText = (p) => (isShares(p) ? `Book ${p.book} bought ${p.qty} shares of ${p.symbol} at ${Number(p.entry).toFixed(2)}`
    : `Book ${p.book} opened ${p.qty}× ${p.contract} for ${Number(p.entry).toFixed(2)} ${p.credit ? 'credit' : 'debit'}`);

  // At a new session day only E, F2 and M still hold something; their day starts from here.
  const heldOvernight = (combos) => new Map([...combos].filter(([, p]) => ['E', 'F2', 'M'].includes(p.book))
    .map(([id, p]) => [id, { ...p, carried: p.total_pnl || 0 }]));

  // A sticky halt lasts the day, restart or not; a startup check or a sign-in halt clears with a restart.
  function haltNote(r) {
    if (!r || !r.halted) return '';
    const until = r.halt_sticky === false ? 'until a restart' : 'today';
    return r.halt_scope === 'A' ? `Book A takes no new entries ${until}; the other books have their own halts.`
      : `No book takes new entries ${until}.`;
  }

  const api = { bookToday, isShares, openedText, heldOvernight, haltNote, riskTotals, liveBlackouts, onChart, openLabel, bar144, zoneSpan, setupNote, exitPlan, exitPlanText, rsiBand, isReviewConfig, recorderPill, managerPill };
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.AgentPanel = api;
})(this);
