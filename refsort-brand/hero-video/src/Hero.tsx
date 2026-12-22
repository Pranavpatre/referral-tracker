/* The home page loop: messy referral DMs become one ranked shortlist. The five messages ARE the five rows: each card
   glides from the pile into the list, gets its score, then the list sorts itself. Every person and role is made up. */
import React from 'react';
import {AbsoluteFill, Easing, Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {C} from './fonts';

const mix = (a: number, b: number, t: number) => a + (b - a) * t;
const ramp = (f: number, a: number, b: number, ease = Easing.bezier(0.22, 1, 0.36, 1)) =>
  interpolate(f, [a, b], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: ease});

const WIN = {x: 130, y: 90, w: 1340, h: 1020};
const ROW = {x: WIN.x + 40, w: WIN.w - 80, h: 142, top: WIN.y + 214, step: 158};

// slot: where it lands first; rank: where it ends up
const ASKS = [
  {who: 'M.K.', via: 'LinkedIn DM', msg: 'Hi! Can you refer me?', role: 'Product Lead', fit: 68, x: 70, y: 110, w: 700, at: 4, slot: 0, rank: 2},
  {who: 'R.N.', via: 'Email', msg: 'Attached: resume_final_v3.pdf', role: 'Data Analyst', fit: 31, x: 760, y: 250, w: 770, at: 12, slot: 1, rank: 4},
  {who: 'S.R.', via: 'InMail', msg: 'Any openings on your team?', role: 'Growth Lead', fit: 84, x: 150, y: 455, w: 740, at: 20, slot: 2, rank: 1},
  {who: 'A.V.', via: 'LinkedIn DM', msg: 'Sharing my profile for the PM role', role: 'Senior Product Manager', fit: 98, x: 660, y: 660, w: 860, at: 28, slot: 3, rank: 0},
  {who: 'J.P.', via: 'Email', msg: 'Just following up on this...', role: 'Backend Engineer', fit: 52, x: 80, y: 880, w: 740, at: 36, slot: 4, rank: 3},
];
const CLUTTER = [
  {x: 860, y: 70, w: 560, at: 8}, {x: 30, y: 300, w: 600, at: 16}, {x: 960, y: 480, w: 580, at: 24}, {x: 40, y: 700, w: 520, at: 32}, {x: 900, y: 930, w: 620, at: 40},
];
const T = {gather: 72, score: 116, sort: 156, focus: 192, click: 226, out: 268};

const verdict = (n: number) => (n >= 75 ? ['Strong fit', C.mint, C.green] : n >= 50 ? ['Possible fit', C.amber, C.amberInk] : ['No match', C.beige, C.muted]);

const Tick: React.FC<{size: number; color: string}> = ({size, color}) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth={3} strokeLinecap="round" strokeLinejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
);

export const Hero: React.FC = () => {
  const f = useCurrentFrame();
  const {fps} = useVideoConfig();
  const pop = (at: number, damping = 16) => spring({frame: f - at + (at < 60 ? 9 : 0), fps, config: {damping, stiffness: 150, mass: 0.7}}) /* the pile starts at once */;
  const gather = ramp(f, T.gather, T.gather + 34, Easing.bezier(0.65, 0, 0.2, 1));
  const win = ramp(f, T.gather + 2, T.gather + 30);
  const focus = ramp(f, T.focus, T.focus + 18);
  const done = pop(T.click + 4, 13);
  const out = ramp(f, T.out, T.out + 16, Easing.inOut(Easing.cubic));
  const count = Math.round(interpolate(f, [6, 58], [3, 47], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'}));
  const inbox = ramp(f, 0, 8) * (1 - ramp(f, T.gather, T.gather + 10));
  const sorted = ramp(f, T.sort + 4, T.sort + 26);

  return (
    <AbsoluteFill style={{background: C.beige, fontFamily: 'Inter', color: C.ink}}>
      <AbsoluteFill style={{opacity: 1 - out, transform: `scale(${mix(1, 0.985, out)})`}}>
        {CLUTTER.map((c, i) => {
          const p = pop(c.at);
          return (
            <div key={i} style={{position: 'absolute', left: c.x, top: c.y, width: c.w, height: 124, borderRadius: 26, background: '#F8F5EE', border: `2px solid ${C.border}`,
              opacity: Math.min(1, p) * (1 - ramp(f, T.gather - 4, T.gather + 12)), transform: `translateY(${mix(40, 0, p)}px)`, padding: '34px 32px'}}>
              <div style={{height: 18, width: '38%', borderRadius: 9, background: '#E8E1D3'}} />
              <div style={{height: 18, width: '74%', borderRadius: 9, background: '#EEE8DC', marginTop: 20}} />
            </div>
          );
        })}

        {/* the one place everything lands */}
        <div style={{position: 'absolute', left: WIN.x, top: WIN.y, width: WIN.w, height: WIN.h, borderRadius: 36, background: '#fff', border: `2px solid ${C.border}`,
          opacity: win, transform: `translateY(${mix(60, 0, win)}px)`}}>
          <div style={{display: 'flex', alignItems: 'center', gap: 22, padding: '34px 42px', height: 124, boxSizing: 'border-box', borderBottom: `2px solid ${C.border}`}}>
            <Img src={staticFile('symbol.svg')} style={{height: 50}} />
            <div style={{fontFamily: 'Plex', fontSize: 36, color: C.ink}}>refsort.com/@you</div>
            <div style={{marginLeft: 'auto', fontSize: 30, fontWeight: 500, color: C.green, background: C.mint, borderRadius: 99, padding: '9px 26px'}}>Every ask, one place</div>
          </div>
          <div style={{position: 'absolute', left: 42, top: 148, fontFamily: 'Jakarta', fontWeight: 600, fontSize: 38, letterSpacing: '-0.015em', wordSpacing: '0.08em'}}>
            <span style={{position: 'absolute', whiteSpace: 'nowrap', opacity: 1 - ramp(f, T.sort - 4, T.sort + 4)}}>Checking each ask against its job</span>
            <span style={{position: 'absolute', whiteSpace: 'nowrap', opacity: sorted}}>Your shortlist, best fit first</span>
          </div>
        </div>

        {ASKS.map((a, i) => {
          const inn = pop(a.at);
          const g = ramp(f, T.gather + a.slot * 3, T.gather + 30 + a.slot * 3, Easing.bezier(0.65, 0, 0.2, 1));
          const s = spring({frame: f - T.sort - a.rank * 2, fps, config: {damping: 19, stiffness: 110, mass: 0.9}});
          const top = a.rank === 0;
          const y = mix(a.y, ROW.top + mix(a.slot, a.rank, s) * ROW.step, g) + (top ? 0 : focus * 2 * ROW.step);
          const x = mix(a.x, ROW.x, g);
          const w = mix(a.w, ROW.w, g);
          const scan = ramp(f, T.score + a.slot * 5, T.score + a.slot * 5 + 22, Easing.out(Easing.cubic));
          const n = Math.round(a.fit * scan);
          const [label, bg, fg] = verdict(a.fit);
          const row = ramp(g, 0.45, 0.85, Easing.linear);
          const dim = top ? 1 : a.rank > 2 ? 1 - ramp(focus, 0, 0.35, Easing.linear) : mix(1, 0.5, focus);
          const moving = Math.sin(Math.PI * Math.min(1, Math.max(0, s))) * (top ? 1 : 0);
          return (
            <div key={a.who} style={{position: 'absolute', left: x, top: y, width: w, height: ROW.h, boxSizing: 'border-box', borderRadius: 26, zIndex: top ? 5 : 1,
              background: '#fff', border: `${top ? mix(2, 4, sorted) : 2}px solid ${top && sorted > 0.5 ? C.green : C.border}`,
              opacity: Math.min(1, inn) * dim, transform: `translateY(${mix(70, 0, inn)}px) scale(${mix(0.94, 1, inn) + moving * 0.02})`,
              boxShadow: `0 ${14 * Math.max(1 - g, moving)}px ${36 * Math.max(1 - g, moving)}px -14px rgba(26,23,18,.18)`, overflow: 'hidden'}}>
              {/* as a message */}
              <div style={{position: 'absolute', inset: 0, padding: '24px 32px', opacity: 1 - ramp(g, 0.15, 0.5, Easing.linear)}}>
                <div style={{display: 'flex', alignItems: 'center', gap: 14, fontSize: 27, color: C.muted}}>
                  <i style={{width: 15, height: 15, borderRadius: 9, background: C.green}} /><b style={{fontWeight: 600, color: C.ink}}>{a.who}</b>{a.via}
                </div>
                <div style={{fontSize: 38, fontWeight: 500, marginTop: 10, whiteSpace: 'nowrap', letterSpacing: '-0.01em'}}>{a.msg}</div>
              </div>
              {/* as a row */}
              <div style={{position: 'absolute', inset: 0, padding: '0 32px', display: 'flex', alignItems: 'center', opacity: row}}>
                <div style={{width: 58, fontFamily: 'Plex', fontSize: 32, color: top ? C.green : C.muted, opacity: sorted}}>{a.rank + 1}</div>
                <div style={{marginLeft: mix(-58, 0, sorted)}}>
                  <div style={{fontFamily: 'Jakarta', fontWeight: 600, fontSize: 38, letterSpacing: '-0.01em', wordSpacing: '0.08em', whiteSpace: 'nowrap'}}>{a.role}</div>
                  <div style={{fontSize: 27, color: C.muted, marginTop: 6}}>{a.who} · {a.via}</div>
                </div>
                <div style={{marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 26, opacity: Math.min(1, scan * 4)}}>
                  <span style={{fontSize: 28, fontWeight: 500, color: fg, background: bg, borderRadius: 99, padding: '9px 24px', whiteSpace: 'nowrap', opacity: ramp(scan, 0.75, 1, Easing.linear)}}>{label}</span>
                  <span style={{fontFamily: 'Plex', fontSize: 46, width: 118, textAlign: 'right', color: top ? C.green : C.ink}}>{n}%</span>
                </div>
              </div>
              <div style={{position: 'absolute', left: 0, bottom: 0, height: 7, width: `${n}%`, background: fg === C.muted ? '#CFC6B6' : fg, opacity: Math.min(1, scan * 4) * (1 - sorted)}} />
            </div>
          );
        })}

        {/* unread count over the pile */}
        <div style={{position: 'absolute', left: 800, top: 1090, transform: `translateX(-50%) translateY(${mix(30, 0, inbox)}px)`, opacity: inbox, background: C.ink, color: C.ground, borderRadius: 99,
          padding: '16px 38px', fontSize: 34, fontWeight: 500, whiteSpace: 'nowrap', zIndex: 9}}>
          <span style={{fontFamily: 'Plex'}}>{count}</span> unread messages
        </div>

        {/* the strongest ask opens up, and gets its answer */}
        <div style={{position: 'absolute', zIndex: 8, left: ROW.x, top: ROW.top + ROW.h + 18, width: ROW.w, boxSizing: 'border-box', background: C.mint, borderRadius: 26, padding: '36px 40px',
          opacity: ramp(f, T.focus + 6, T.focus + 14), transform: `translateY(${mix(-24, 0, ramp(f, T.focus + 4, T.focus + 20))}px)`}}>
          <div style={{display: 'flex', gap: 44, fontSize: 33, fontWeight: 500}}>
            {['Function', 'Must-haves', 'Seniority'].map((t, i) => {
              const p = pop(T.focus + 8 + i * 5);
              return (
                <span key={t} style={{display: 'flex', alignItems: 'center', gap: 14, opacity: Math.min(1, p)}}>
                  <i style={{width: 44, height: 44, borderRadius: 30, background: C.green, display: 'grid', placeItems: 'center', transform: `scale(${p})`}}><Tick size={28} color="#fff" /></i>{t}
                </span>
              );
            })}
          </div>
          <div style={{fontSize: 32, lineHeight: 1.45, color: C.muted, margin: '26px 0 30px'}}>6 years in B2B SaaS platforms. Scaled checkout flows.</div>
          <div style={{position: 'relative', height: 92}}>
            <div style={{position: 'absolute', display: 'flex', alignItems: 'center', gap: 16, height: 92, borderRadius: 20, padding: '0 40px', fontSize: 34, fontWeight: 600, whiteSpace: 'nowrap',
              background: C.green, color: '#fff', transform: `scale(${1 - 0.05 * Math.sin(Math.PI * ramp(f, T.click - 2, T.click + 8, Easing.linear))})`}}>
              {f < T.click + 4 ? "I've referred them" : <><span style={{display: 'grid', transform: `scale(${done})`}}><Tick size={38} color="#fff" /></span>Referred</>}
            </div>
          </div>
        </div>
        <svg width={64} height={64} viewBox="0 0 24 24" style={{position: 'absolute', zIndex: 10, opacity: ramp(f, T.focus + 14, T.focus + 20) * (1 - ramp(f, T.click + 14, T.click + 22)),
          left: mix(1180, 440, ramp(f, T.focus + 14, T.click - 3, Easing.inOut(Easing.cubic))), top: mix(1010, 742, ramp(f, T.focus + 14, T.click - 3, Easing.inOut(Easing.cubic)))}}>
          <path d="M5 3l14 8.5-6.2 1.3L9.6 19z" fill={C.ink} stroke="#fff" strokeWidth={1.6} strokeLinejoin="round" />
        </svg>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
