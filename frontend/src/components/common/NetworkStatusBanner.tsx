import React, { useEffect, useState } from 'react';
import { WifiOff, Wifi } from 'lucide-react';
import { subscribeNetworkStatus } from '../../services/nativeBridge';

export const NetworkStatusBanner: React.FC = () => {
  const [isOnline, setIsOnline] = useState(true);
  const [showReconnected, setShowReconnected] = useState(false);

  useEffect(() => {
    let cleanup: (() => void) | undefined;
    let wasOffline = false;

    subscribeNetworkStatus((connected) => {
      setIsOnline(connected);
      if (!connected) {
        wasOffline = true;
        setShowReconnected(false);
      } else if (wasOffline) {
        wasOffline = false;
        setShowReconnected(true);
        setTimeout(() => setShowReconnected(false), 3000);
      }
    }).then((fn) => {
      cleanup = fn;
    });

    return () => {
      if (cleanup) cleanup();
    };
  }, []);

  if (isOnline && !showReconnected) return null;

  return (
    <div
      className={`fixed top-0 left-0 right-0 z-[100] px-4 py-2 text-xs font-semibold flex items-center justify-center gap-2 shadow-md safe-top ${
        !isOnline
          ? 'bg-rose-600 text-white'
          : 'bg-emerald-600 text-white'
      }`}
    >
      {!isOnline ? (
        <>
          <WifiOff className="w-4 h-4 shrink-0" />
          <span>No internet connection — clinical actions require an active secure HTTPS connection.</span>
        </>
      ) : (
        <>
          <Wifi className="w-4 h-4 shrink-0" />
          <span>Connection restored.</span>
        </>
      )}
    </div>
  );
};
