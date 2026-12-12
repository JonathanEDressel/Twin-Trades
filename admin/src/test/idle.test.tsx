import { act, renderHook } from '@testing-library/react';
import { useIdleTimer } from '@/auth/useIdleTimer';

describe('idle sign-out', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('warns at 14 minutes and signs out at 15', () => {
    const onIdle = vi.fn();
    const { result } = renderHook(() => useIdleTimer(true, onIdle));
    act(() => vi.advanceTimersByTime(14 * 60_000 + 5_000));
    expect(result.current.warning).toBe(true);
    expect(onIdle).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(60_000));
    expect(onIdle).toHaveBeenCalledTimes(1);
    act(() => vi.advanceTimersByTime(10 * 60_000));
    expect(onIdle).toHaveBeenCalledTimes(1);
  });

  it('input resets the clock', () => {
    const onIdle = vi.fn();
    renderHook(() => useIdleTimer(true, onIdle));
    act(() => vi.advanceTimersByTime(10 * 60_000));
    act(() => {
      window.dispatchEvent(new KeyboardEvent('keydown'));
    });
    act(() => vi.advanceTimersByTime(10 * 60_000));
    expect(onIdle).not.toHaveBeenCalled();
  });

  it('signs out at once after the machine slept past the limit', () => {
    const onIdle = vi.fn();
    renderHook(() => useIdleTimer(true, onIdle));
    // The clock jumps without timers firing (sleep), then the user comes back.
    act(() => vi.setSystemTime(Date.now() + 20 * 60_000));
    act(() => {
      window.dispatchEvent(new KeyboardEvent('keydown'));
    });
    expect(onIdle).toHaveBeenCalledTimes(1);
  });

  it('does nothing while signed out', () => {
    const onIdle = vi.fn();
    renderHook(() => useIdleTimer(false, onIdle));
    act(() => vi.advanceTimersByTime(60 * 60_000));
    expect(onIdle).not.toHaveBeenCalled();
  });
});
