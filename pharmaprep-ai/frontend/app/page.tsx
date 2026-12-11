'use client';

import { useEffect } from 'react';
import App from '../src/App';
import { AppProvider } from '../src/lib/store';

function LowPowerHint() {
  useEffect(() => {
    const nav = navigator as Navigator & { deviceMemory?: number };
    if ((navigator.hardwareConcurrency || 8) <= 4 || (nav.deviceMemory || 8) <= 2) {
      document.documentElement.classList.add('low-power');
    }
    return () => document.documentElement.classList.remove('low-power');
  }, []);
  return null;
}

export default function HomePage() {
  return <AppProvider><LowPowerHint /><App /></AppProvider>;
}
