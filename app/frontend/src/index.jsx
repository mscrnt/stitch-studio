import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import AppErrorBoundary from './components/AppErrorBoundary';
import { startShell } from './offline/shell';
import { invited } from './access/invite.ts';
import { mailed } from './mail/link.ts';
import { returned as ravelryReturned } from './ravelry/returned.ts';
import { takePatternPath } from './community/link.ts';
import './index.css';
import './safeAreas.css';
import './recipeSurface.css';
// Self-hosted fonts via @fontsource — no Google CDN requests at runtime
import '@fontsource/playfair-display/400.css';
import '@fontsource/playfair-display/600.css';
import '@fontsource/playfair-display/700.css';
import '@fontsource/dm-sans/300.css';
import '@fontsource/dm-sans/400.css';
import '@fontsource/dm-sans/500.css';
import '@fontsource/dm-sans/600.css';

takePatternPath();   // ST-181: a shared link to a Community pattern
startShell(import.meta.env.PROD);
invited.watch();
mailed.watch();
ravelryReturned.watch();

const root = ReactDOM.createRoot(document.getElementById('root'));
root.render(
  <AppErrorBoundary>
    <App />
  </AppErrorBoundary>
);
