'use client';

import React, { useEffect } from 'react';
import ErrorView from '@/components/ErrorView';

export default function DashboardError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error('Dashboard Render Error:', error);
  }, [error]);

  return (
    <ErrorView
      error={error}
      reset={reset}
      title="Something Interrupted the Editor"
      subtitle="An unexpected display error occurred. Click retry to recover without leaving your dashboard."
      statusCode="DASHBOARD ERROR"
    />
  );
}
