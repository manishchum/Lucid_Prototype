import React from 'react';
import { LoadingProgress } from '@/components/LoadingProgress';

const LoadingSpinner: React.FC = () => {
  return <LoadingProgress label="Loading..." size={120} fullScreen={false} />;
};

export default LoadingSpinner;
