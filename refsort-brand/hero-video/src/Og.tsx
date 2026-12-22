import React from 'react';
import {AbsoluteFill, Img, staticFile} from 'remotion';
import {C} from './fonts';
const rows = [['Senior Product Manager', '98%', C.green], ['Growth Lead', '84%', C.ink], ['Product Lead', '68%', C.ink]];
export const Og: React.FC = () => (
  <AbsoluteFill style={{background: C.ground, fontFamily: 'Inter', color: C.ink, padding: '64px 60px', display: 'flex', flexDirection: 'row', gap: 48, alignItems: 'center'}}>
    <div style={{width: 560}}>
      <Img src={staticFile('primary.svg')} style={{height: 44}} />
      <div style={{fontFamily: 'Jakarta', fontWeight: 600, fontSize: 56, lineHeight: 1.1, letterSpacing: '-0.025em', wordSpacing: '0.06em', marginTop: 48}}>Turn messy referral DMs into a fit-sorted shortlist.</div>
      <div style={{fontSize: 25, color: C.muted, marginTop: 28}}>Your referral assistant. Free.</div>
    </div>
    <div style={{flex: 1, display: 'grid', gap: 16}}>
      {rows.map(([r, n, c], i) => (
        <div key={r} style={{background: '#fff', border: `${i ? 1.5 : 3}px solid ${i ? C.border : C.green}`, borderRadius: 18, padding: '30px 26px', display: 'flex', justifyContent: 'space-between', alignItems: 'center'}}>
          <span style={{fontWeight: 600, fontSize: 25, whiteSpace: 'nowrap'}}>{r}</span><span style={{fontFamily: 'Plex', fontSize: 30, color: c}}>{n}</span>
        </div>
      ))}
    </div>
  </AbsoluteFill>
);
