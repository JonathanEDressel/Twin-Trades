import * as React from 'react';
import { IDLE_TIMEOUT_MS, IDLE_WARNING_MS } from '@/config';

const ACTIVITY_EVENTS = ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart'] as const;
const CHECK_EVERY_MS = 5_000;

/**
 * Sign out after IDLE_TIMEOUT_MS without user input (background polling doesn't
 * count), with a warning IDLE_WARNING_MS before. Uses wall-clock time, so a
 * sleeping laptop or a background tab is signed out as soon as it wakes.
 */
export function useIdleTimer(active: boolean, onIdle: () => void) {
  const lastActivity = React.useRef(0);
  const [warning, setWarning] = React.useState(false);
  const onIdleRef = React.useRef(onIdle);
  React.useEffect(() => {
    onIdleRef.current = onIdle;
  }, [onIdle]);

  const stayActive = React.useCallback(() => {
    lastActivity.current = Date.now();
    setWarning(false);
  }, []);

  React.useEffect(() => {
    if (!active) return;
    lastActivity.current = Date.now();
    let fired = false;

    const check = () => {
      if (fired) return;
      const idle = Date.now() - lastActivity.current;
      if (idle >= IDLE_TIMEOUT_MS) {
        fired = true;
        setWarning(false);
        onIdleRef.current();
      } else {
        setWarning(idle >= IDLE_TIMEOUT_MS - IDLE_WARNING_MS);
      }
    };
    let lastMark = 0;
    const onActivity = () => {
      const now = Date.now();
      if (now - lastMark < 1000) return;
      lastMark = now;
      if (now - lastActivity.current >= IDLE_TIMEOUT_MS) return check();
      lastActivity.current = now;
      setWarning(false);
    };

    ACTIVITY_EVENTS.forEach((e) => window.addEventListener(e, onActivity, { passive: true }));
    document.addEventListener('visibilitychange', check);
    const timer = window.setInterval(check, CHECK_EVERY_MS);
    return () => {
      ACTIVITY_EVENTS.forEach((e) => window.removeEventListener(e, onActivity));
      document.removeEventListener('visibilitychange', check);
      window.clearInterval(timer);
    };
  }, [active]);

  return { warning: active && warning, stayActive };
}
