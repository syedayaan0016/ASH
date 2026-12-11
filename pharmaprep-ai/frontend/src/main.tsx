import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { AppProvider } from './lib/store';
import './styles/tokens.css';
import './styles/glass.css';
import './styles/app.css';

// Low-power mode: fewer blurred layers and no ambient gradients on weak devices.
const lowPower = (navigator.hardwareConcurrency || 8) <= 4 || (navigator as any).deviceMemory <= 2;
if (lowPower) document.documentElement.classList.add('low-power');

createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AppProvider><App /></AppProvider>
  </React.StrictMode>,
);
