import React from 'react';
import ReactDOM from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createBrowserRouter, Navigate, RouterProvider } from 'react-router-dom';

import { Shell } from './app/Shell';
import { PricingAccessGate } from './routes/PricingAccessGate';
import { goldenEyeApi } from './lib/goldenEyeApi';
import { retryDelayMs, shouldRetryQuery } from './lib/api';
import { lazyPage } from './lib/lazyPage';

import './styles.css';

// Each page is downloaded when it is first opened (see lazyPage).
const GapPage = lazyPage(() => import('./routes/GapPage'), 'GapPage');
const PricingDashboard = lazyPage(() => import('./routes/PricingDashboard'), 'PricingDashboard');
const ConsumerVoiceDashboard = lazyPage(() => import('./routes/ConsumerVoiceDashboard'), 'ConsumerVoiceDashboard');
const ProductIntelligencePage = lazyPage(() => import('./routes/ProductIntelligencePage'), 'ProductIntelligencePage');
const SocialIntelligenceDashboard = lazyPage(() => import('./routes/SocialIntelligenceDashboard'), 'SocialIntelligenceDashboard');
const AvailabilityDashboard = lazyPage(() => import('./routes/AvailabilityDashboard'), 'AvailabilityDashboard');
const ProductMapPage = lazyPage(() => import('./routes/ProductMapPage'), 'ProductMapPage');
const WeeklyBriefDashboard = lazyPage(() => import('./routes/WeeklyBriefDashboard'), 'WeeklyBriefDashboard');
const GoldenEyePage = lazyPage(() => import('./routes/GoldenEyePage'), 'GoldenEyePage');

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: shouldRetryQuery,
      retryDelay: retryDelayMs,
      staleTime: 10 * 60_000,
      gcTime: 30 * 60_000,
      refetchOnWindowFocus: false,
    },
  },
});

const router = createBrowserRouter([
  {
    element: <Shell />,
    children: [
      {
        path: '/',
        element: <Navigate to="/pricing" replace />,
      },
      {
        path: '/pricing',
        element: <PricingAccessGate><PricingDashboard /></PricingAccessGate>,
      },
      {
        path: '/pricing/gap',
        element: <PricingAccessGate><GapPage /></PricingAccessGate>,
      },
      {
        path: '/availability',
        element: <PricingAccessGate
          title="Availability Intelligence"
          description="This page contains sensitive inventory availability information. Enter the access password to continue."
          buttonLabel="Enter Availability"
        ><AvailabilityDashboard /></PricingAccessGate>,
      },
      {
        path: '/weekly-brief',
        element: <WeeklyBriefDashboard />,
      },
      {
        path: '/consumer-voice',
        element: <ConsumerVoiceDashboard />,
      },
      {
        path: '/products',
        element: <ProductIntelligencePage />,
      },
      {
        path: '/products/map',
        element: <ProductMapPage />,
      },
      {
        path: '/social-intelligence',
        element: <SocialIntelligenceDashboard />,
      },
      {
        path: '/golden-eye',
        element: <PricingAccessGate
          auth={goldenEyeApi}
          title="Golden Eye"
          description="This module is in a confidential test phase. Enter its password to continue."
          buttonLabel="Enter Golden Eye"
        ><GoldenEyePage /></PricingAccessGate>,
      },
    ],
  },
]);


ReactDOM.createRoot(
  document.getElementById('root')!
).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </React.StrictMode>
);
