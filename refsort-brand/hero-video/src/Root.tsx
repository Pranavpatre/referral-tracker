import React from 'react';
import {Composition, Still} from 'remotion';
import {Hero} from './Hero';
import {Og} from './Og';
export const Root: React.FC = () => (
  <>
    <Composition id="Hero" component={Hero} durationInFrames={285} fps={30} width={1600} height={1200} />
    <Still id="Og" component={Og} width={1200} height={630} />
  </>
);
