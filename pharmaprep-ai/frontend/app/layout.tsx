import type { Metadata, Viewport } from 'next';
import '../src/styles/tokens.css';
import '../src/styles/glass.css';
import '../src/styles/app.css';

export const metadata: Metadata = {
  title: 'PharmaPrep AI',
  description: 'Affordable AI-assisted revision for pharmacy students.',
  applicationName: 'PharmaPrep AI',
  appleWebApp: { capable: true, title: 'PharmaPrep AI', statusBarStyle: 'black-translucent' },
};

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  viewportFit: 'cover',
  themeColor: '#070B14',
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
